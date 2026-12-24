"""
Written by: Gemini 4 Neon
Reviewed by: pending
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
    check_move,
    check_targets,
    unclear_decision,
)
from sk8r.guard.commands.targets import evaluate_command_target
from sk8r.guard.commands.tokens import UNKNOWN, VARIABLE, Token
from sk8r.guard.models import GuardDecision

PS_DELETE = frozenset({"remove-item", "ri", "rm", "rmdir", "del", "erase", "rd"})
PS_MOVE = frozenset({"move-item", "mi", "mv", "move"})
PS_RENAME = frozenset({"rename-item", "rni", "ren"})
_PS_SKIP_FLAGS = ("-filter", "-include", "-exclude", "-erroraction", "-ea", "-warningaction", "-wa", "-credential", "-stream")
_PS_SPLAT_RE = re.compile(r"^@[A-Za-z_]\w*$")
_PS_GLUED_ASSIGN_RE = re.compile(rf"^{VARIABLE}([^{VARIABLE}]+){VARIABLE}(\+=|-=|\*=|/=|%=|=)(.*)$")
_PS_OP_START_RE = re.compile(r"^(\+=|-=|\*=|/=|%=|=)(.*)$")


def _classify_ps_flag(arg: str) -> tuple[str, str | None]:
    flag, has_colon, inline = arg.partition(":")
    low = flag.lower()
    val = inline if has_colon else None
    if low == "-lp" or (len(low) >= 2 and "-path".startswith(low)) or (len(low) >= 3 and "-literalpath".startswith(low)):
        return "path", val
    if (len(low) >= 2 and "-destination".startswith(low)) or (len(low) >= 2 and "-newname".startswith(low)):
        return "dest", val
    if any(len(low) >= 2 and name.startswith(low) for name in _PS_SKIP_FLAGS):
        return "skip", val
    return "switch", val


def check_ps_cmd(name: str, args: list[str], state: CommandState, *, piped: bool) -> GuardDecision | None:
    sources: list[str] = []
    destination: str | None = None
    positional: list[str] = []
    idx = 0
    while idx < len(args):
        arg = args[idx]
        if _PS_SPLAT_RE.match(arg):
            return unclear_decision(f"Splatted argument `{arg}` is not clear.")
        if arg == ",":
            idx += 1
            continue
        if arg.startswith("-") and len(arg) > 1:
            kind, inline = _classify_ps_flag(arg)
            if kind == "path":
                if inline is not None:
                    sources.append(inline)
                elif idx + 1 < len(args) and args[idx + 1] != ",":
                    idx += 1
                    sources.append(args[idx])
                while idx + 2 < len(args) and args[idx + 1] == ",":
                    idx += 2
                    sources.append(args[idx])
            elif kind == "dest":
                if inline is not None:
                    destination = inline
                elif idx + 1 < len(args):
                    idx += 1
                    destination = args[idx]
            elif kind == "skip" and inline is None and idx + 1 < len(args):
                idx += 1
        else:
            positional.append(arg)
        idx += 1
    if name in PS_DELETE:
        targets = sources + positional
        if not targets and piped:
            return unclear_decision("The targets for Remove-Item come through a pipeline and are not clear.")
        return check_targets(targets, state)
    if name in PS_MOVE:
        if not sources and positional:
            if destination is None and len(positional) >= 2:
                sources, destination = positional[:-1], positional[-1]
            else:
                sources = positional
        elif sources and positional:
            if destination is None and len(positional) == 1:
                destination = positional[0]
            else:
                sources.extend(positional)
        if not sources and piped:
            return unclear_decision("The targets for Move-Item come through a pipeline and are not clear.")
        return check_move(sources, destination, state)
    if not sources and positional:
        sources = [positional[0]]
        if destination is None and len(positional) >= 2:
            destination = positional[1]
    elif sources and positional and destination is None:
        destination = positional[0]
    if not sources and piped:
        return unclear_decision("The targets for Rename-Item come through a pipeline and are not clear.")
    issue = check_targets(sources, state)
    if issue is not None or destination is None or not sources:
        return issue
    for src in sources:
        if UNKNOWN in src:
            continue
        for cwd in state.cwds:
            src_path = normalize_shell_path(src, shell=state.shell, cwd=cwd)
            if src_path is not None:
                dst = str(src_path.parent / destination)
                issue = evaluate_command_target(dst, cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=True)
                if issue is not None:
                    return issue
    return None


def _eval_join_path(inner: list[Token], state: CommandState) -> list[str] | None:
    if not inner or inner[0].operator or inner[0].text.lower() != "join-path":
        return None
    parts: list[list[str]] = []
    idx = 1
    while idx < len(inner):
        tok = inner[idx]
        if tok.operator:
            return None
        low = tok.text.lower()
        if low in ("-path", "-childpath", "-additionalchildpath"):
            idx += 1
            continue
        if low.startswith("-"):
            return None
        vals = list(expand_vars(tok.text, state.env, state.cwds, powershell=True))
        if not vals or any(UNKNOWN in v for v in vals):
            return None
        parts.append(vals)
        idx += 1
    if len(parts) < 2:
        return None
    joined = parts[0]
    for nxt in parts[1:]:
        joined = [str(Path(a) / b) for a in joined for b in nxt]
        if len(joined) > 16:
            return None
    return joined


def eval_ps_group(
    inner: list[Token],
    state: CommandState,
    eval_tokens_fn: Callable[[list[Token], CommandState, bool], GuardDecision | None],
    clone_fn: Callable[[CommandState, str | None], CommandState],
) -> tuple[list[str], GuardDecision | None]:
    if is_ps_literal_list(inner):
        values = [v for tok in inner if not tok.operator for v in expand_vars(tok.text, state.env, state.cwds, powershell=True)]
        return values, None
    if (joined := _eval_join_path(inner, state)) is not None:
        return joined, None
    return [UNKNOWN], eval_tokens_fn(inner, clone_fn(state, "powershell"), False)


def _split_ps_assign(tokens: list[Token]) -> tuple[str, str, list[Token]] | None:
    if not tokens or tokens[0].operator or not tokens[0].text.startswith(VARIABLE):
        return None
    if glued := _PS_GLUED_ASSIGN_RE.match(tokens[0].text):
        var_name, op, rest = glued.group(1).lower(), glued.group(2), glued.group(3)
        rhs = ([Token(rest, quoted=tokens[0].quoted)] if rest else []) + tokens[1:]
        return var_name, op, rhs
    if len(tokens) >= 2 and not tokens[1].operator and (op_m := _PS_OP_START_RE.match(tokens[1].text)):
        var_name = tokens[0].text.strip(VARIABLE).lower()
        op, rest = op_m.group(1), op_m.group(2)
        rhs = ([Token(rest, quoted=tokens[1].quoted)] if rest else []) + tokens[2:]
        return var_name, op, rhs
    return None


def eval_ps_assign(
    tokens: list[Token],
    sep: str,
    state: CommandState,
    *,
    piped: bool,
    eval_stmt_fn: Callable[[list[Token], str, CommandState, bool, bool], GuardDecision | None],
    eval_tokens_fn: Callable[[list[Token], CommandState, bool], GuardDecision | None],
    clone_fn: Callable[[CommandState, str | None], CommandState],
) -> tuple[bool, GuardDecision | None]:
    parsed = _split_ps_assign(tokens)
    if parsed is None:
        return False, None
    var_name, op, rhs = parsed
    if op != "=":
        state.env[var_name] = (UNKNOWN,)
        if not rhs or is_ps_literal_list(rhs):
            return True, None
        return True, eval_stmt_fn(rhs, sep, state, piped, False)
    if not rhs:
        state.env[var_name] = (UNKNOWN,)
        return True, None
    if is_ps_literal_list(rhs):
        vals = [v for t in rhs if not t.operator for v in expand_vars(t.text, state.env, state.cwds, powershell=True)]
        state.env[var_name] = tuple(vals)
        return True, None
    if (joined := _eval_join_path(rhs, state)) is not None:
        state.env[var_name] = tuple(joined)
        return True, None
    if len(rhs) >= 2 and rhs[0].operator and rhs[0].text in ("(", "@(") and rhs[-1].operator and rhs[-1].text == ")":
        vals, issue = eval_ps_group(rhs[1:-1], state, eval_tokens_fn, clone_fn)
        state.env[var_name] = tuple(vals)
        return True, issue
    state.env[var_name] = (UNKNOWN,)
    return True, eval_stmt_fn(rhs, sep, state, piped, False)
