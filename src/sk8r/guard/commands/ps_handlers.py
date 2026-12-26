"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from sk8r.guard.commands.context import normalize_shell_path
from sk8r.guard.commands.expand import expand_vars, is_ps_literal_list
from sk8r.guard.commands.handlers import (
    CommandState,
    check_across_cwds,
    check_move,
    check_targets,
    clone_state,
)
from sk8r.guard.commands.targets import evaluate_command_target, unclear_decision
from sk8r.guard.commands.token_helpers import norm_ps_dash
from sk8r.guard.commands.tokens import UNKNOWN, VARIABLE, Token
from sk8r.guard.models import GuardDecision

PS_DELETE = frozenset({"remove-item", "ri", "rm", "rmdir", "del", "erase", "rd"})
PS_MOVE = frozenset({"move-item", "mi", "mv", "move"})
PS_RENAME = frozenset({"rename-item", "rni", "ren"})
PS_COMPARISONS = frozenset({
    "-eq", "-ne", "-gt", "-ge", "-lt", "-le", "-like", "-notlike", "-match", "-notmatch", "-and", "-or",
})
_PS_SKIP_FLAGS = (
    "-filter", "-include", "-exclude", "-erroraction", "-ea",
    "-warningaction", "-wa", "-credential", "-stream",
)
_PS_SPLAT_RE = re.compile(r"^@[A-Za-z_]\w*$")
_PS_GLUED_ASSIGN_RE = re.compile(rf"^{VARIABLE}([^{VARIABLE}]+){VARIABLE}(\+=|-=|\*=|/=|%=|=)(.*)$")
_PS_OP_START_RE = re.compile(r"^(\+=|-=|\*=|/=|%=|=)(.*)$")


def _classify_ps_flag(arg: str) -> tuple[str, str | None]:
    flag, has_colon, inline = norm_ps_dash(arg).partition(":")
    low, val = flag.lower(), (inline if has_colon else None)
    if low == "-lp" or (len(low) >= 2 and "-path".startswith(low)) or (
        len(low) >= 3 and "-literalpath".startswith(low)
    ):
        return "path", val
    if len(low) >= 2 and ("-destination".startswith(low) or "-newname".startswith(low)):
        return "dest", val
    if len(low) >= 2 and any(name.startswith(low) for name in _PS_SKIP_FLAGS):
        return "skip", val
    return "switch", val


def check_ps_cmd(
    name: str, args: list[str], state: CommandState, *, piped: bool
) -> GuardDecision | None:
    sources, destination, positional, idx = [], None, [], 0
    while idx < len(args):
        arg = args[idx]
        if _PS_SPLAT_RE.match(arg):
            return unclear_decision(f"Splatted argument `{arg}` is not clear.")
        if arg == ",":
            idx += 1
            continue
        norm_arg = norm_ps_dash(arg)
        if norm_arg.startswith("-") and len(norm_arg) > 1:
            kind, inline = _classify_ps_flag(norm_arg)
            has_next = idx + 1 < len(args)
            if kind == "path":
                val = inline if inline is not None else (
                    args[idx + 1] if has_next and args[idx + 1] != "," else None
                )
                idx += 1 if (inline is None and val is not None) else 0
                if val is not None:
                    sources.append(val)
                while idx + 2 < len(args) and args[idx + 1] == ",":
                    idx += 2
                    sources.append(args[idx])
            elif kind == "dest":
                destination = inline if inline is not None else (args[idx + 1] if has_next else destination)
                idx += 1 if (inline is None and has_next) else 0
            elif kind == "skip" and inline is None and has_next:
                idx += 1
        else:
            positional.append(arg)
        idx += 1
    if name in PS_DELETE:
        targets = sources + positional
        if not targets and piped:
            return unclear_decision("The targets for Remove-Item come through a pipeline and are not clear.")
        return check_targets(targets, state)
    is_move = name in PS_MOVE
    if not sources and positional:
        if destination is None and len(positional) >= 2:
            sources = positional[:-1] if is_move else [positional[0]]
            destination = positional[-1] if is_move else positional[1]
        else:
            sources = positional if is_move else [positional[0]]
    elif sources and positional:
        if destination is None and (not is_move or len(positional) == 1):
            destination = positional[0]
        elif is_move:
            sources.extend(positional)
    if not sources and piped:
        label = "Move-Item" if is_move else "Rename-Item"
        return unclear_decision(f"The targets for {label} come through a pipeline and are not clear.")
    if is_move:
        return check_move(sources, destination, state)
    if (issue := check_targets(sources, state)) is not None or destination is None or not sources:
        return issue
    for src in sources:
        if UNKNOWN in src:
            continue
        issue = check_across_cwds(
            destination, state,
            lambda cwd, s=src, dst=destination: (
                None if (p := normalize_shell_path(s, shell=state.shell, cwd=cwd)) is None
                else evaluate_command_target(
                    str(p.parent / dst), cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=True
                )
            ),
        )
        if issue is not None:
            return issue
    return None


def eval_join_path(
    inner: list[Token], env: dict[str, tuple[str, ...]], cwds: list[Path | None]
) -> list[str] | None:
    if not inner or inner[0].operator or inner[0].text.lower() != "join-path":
        return None
    parts: list[list[str]] = []
    for tok in inner[1:]:
        if tok.operator:
            return None
        low = norm_ps_dash(tok.text).lower()
        if low in ("-path", "-childpath", "-additionalchildpath"):
            continue
        if low.startswith("-"):
            return None
        vals = list(expand_vars(tok.text, env, cwds, powershell=True))
        if not vals or any(UNKNOWN in v for v in vals):
            return None
        parts.append(vals)
    if len(parts) < 2:
        return None
    joined = parts[0]
    for nxt in parts[1:]:
        joined = [
            (b or a) if (not a or not b) else (a.rstrip("/\\") + "/" + b.lstrip("/\\"))
            for a in joined for b in nxt
        ]
        if len(joined) > 16:
            return None
    return joined


def eval_ps_group(
    inner: list[Token], state: CommandState,
    eval_tokens_fn: Callable[[list[Token], CommandState, bool], GuardDecision | None],
) -> tuple[list[str], GuardDecision | None]:
    if is_ps_literal_list(inner):
        return [
            v for tok in inner if not tok.operator
            for v in expand_vars(tok.text, state.env, state.cwds, powershell=True)
        ], None
    if (joined := eval_join_path(inner, state.env, state.cwds)) is not None:
        return joined, None
    return [UNKNOWN], eval_tokens_fn(inner, clone_state(state, "powershell"), False)


def split_ps_assign(tokens: list[Token]) -> tuple[str, str, list[Token]] | None:
    if not tokens or tokens[0].operator or not tokens[0].text.startswith(VARIABLE):
        return None
    if glued := _PS_GLUED_ASSIGN_RE.match(tokens[0].text):
        rest = glued.group(3)
        tail = ([Token(rest, quoted=tokens[0].quoted)] if rest else []) + tokens[1:]
        return glued.group(1).lower(), glued.group(2), tail
    if len(tokens) >= 2 and not tokens[1].operator and (op_m := _PS_OP_START_RE.match(tokens[1].text)):
        rest = op_m.group(2)
        tail = ([Token(rest, quoted=tokens[1].quoted)] if rest else []) + tokens[2:]
        return tokens[0].text.strip(VARIABLE).lower(), op_m.group(1), tail
    return None
