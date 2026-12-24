"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Callable
from pathlib import Path

from sk8r.guard.commands.context import normalize_shell_path
from sk8r.guard.commands.expand import expand_braces, expand_vars, find_matching_paren
from sk8r.guard.commands.handlers import (
    ASSIGN_RE,
    COMPOUND_ASSIGN_RE,
    MAX_CWDS,
    MAX_DIR_STACK,
    CommandState,
    cmd_name,
)
from sk8r.guard.commands.ps_handlers import eval_ps_group
from sk8r.guard.commands.tokens import UNKNOWN, Token, tokenize
from sk8r.guard.models import GuardDecision

_STACK_ROTATE_RE = re.compile(r"^[+-]\d+$")
_PS_VALUE_FLAGS = frozenset(
    {
        "-executionpolicy",
        "-ep",
        "-windowstyle",
        "-w",
        "-workingdirectory",
        "-wd",
        "-inputformat",
        "-outputformat",
        "-configurationname",
        "-settingsfile",
        "-file",
        "-f",
    }
)
_SAFE_EVAL_CMDS = frozenset(
    {"ssh-agent", "direnv", "brew", "pyenv", "rbenv", "nodenv", "starship", "zoxide", "fnm", "mise"}
)


def clone_state(state: CommandState, shell: str | None = None) -> CommandState:
    return CommandState(
        shell=state.shell if shell is None else shell,
        ctx=state.ctx,
        cwds=list(state.cwds),
        env=dict(state.env),
        old_cwds=list(state.old_cwds),
        dir_stack=[list(s) for s in state.dir_stack],
        depth=state.depth + 1,
        budget=state.budget,
        created_dirs=set(state.created_dirs),
    )


def merge_uncertain(
    state: CommandState,
    prev_cwds: list[Path | None],
    prev_env: dict[str, tuple[str, ...]],
) -> None:
    merged = list(dict.fromkeys((*prev_cwds, *state.cwds)))
    state.cwds = merged if len(merged) <= MAX_CWDS else [None]
    for key in set(state.env) | set(prev_env):
        if state.env.get(key) != prev_env.get(key):
            state.env[key] = (UNKNOWN,)


def extract_cd_target(args: list[str], *, shell: str, cmd_mode: bool = False) -> str | None:
    if cmd_mode:
        return next((a for a in args if not (a.startswith("/") and "/" not in a[1:])), None)
    if shell == "powershell":
        idx = 0
        while idx < len(args):
            arg = args[idx]
            if arg == ",":
                idx += 1
                continue
            if arg.startswith("-") and len(arg) > 1:
                flag, has_colon, inline = arg.partition(":")
                low = flag.lower()
                if low == "-lp" or "-path".startswith(low) or "-literalpath".startswith(low):
                    return inline if has_colon else (args[idx + 1] if idx + 1 < len(args) else None)
                idx += 1
                continue
            return arg
        return None
    return next((a for a in args if a == "-" or _STACK_ROTATE_RE.match(a) or not a.startswith("-")), None)


def compute_next_cwds(
    target_raw: str | None,
    *,
    shell: str,
    cwds: list[Path | None],
    old_cwds: list[Path | None],
    push: bool = False,
) -> list[Path | None] | None:
    if target_raw is None:
        return [Path.home()] if (shell == "bash" and not push) else None
    if target_raw == "-":
        return list(old_cwds)
    if push and _STACK_ROTATE_RE.match(target_raw):
        return [None]
    if UNKNOWN in target_raw:
        return [None]
    return list(dict.fromkeys(normalize_shell_path(target_raw, shell=shell, cwd=c) for c in cwds))


def merge_cwds(
    cwds: list[Path | None],
    next_cwds: list[Path | None],
    sep: str,
    *,
    max_cwds: int,
    created_dirs: set[Path] | None = None,
) -> list[Path | None]:
    if sep == "&&":
        return next_cwds if len(next_cwds) <= max_cwds else [None]
    if sep == "||":
        combined = list(dict.fromkeys((*cwds, *next_cwds)))
        return combined if len(combined) <= max_cwds else [None]
    combined: list[Path | None] = []
    for old, new in zip(cwds, next_cwds, strict=False):
        exists = new is not None and (new.is_dir() or (created_dirs is not None and new in created_dirs))
        for item in ((new,) if exists else (old, new)):
            if item not in combined:
                combined.append(item)
    result = combined or next_cwds
    return result if len(result) <= max_cwds else [None]


def update_cwd(target_raw: str | None, sep: str, state: CommandState, *, push: bool = False) -> None:
    prev = list(state.cwds)
    if push and target_raw is None:
        if state.dir_stack:
            top = state.dir_stack[-1]
            state.dir_stack[-1] = prev
            state.old_cwds, state.cwds = prev, merge_cwds(prev, top, sep, max_cwds=MAX_CWDS, created_dirs=state.created_dirs)
        else:
            state.cwds = [None]
        return
    next_cwds = compute_next_cwds(target_raw, shell=state.shell, cwds=state.cwds, old_cwds=state.old_cwds, push=push)
    if next_cwds is None:
        return
    if push and sep != "||" and len(state.dir_stack) < MAX_DIR_STACK:
        state.dir_stack.append(prev)
    state.old_cwds = prev
    state.cwds = merge_cwds(prev, next_cwds, sep, max_cwds=MAX_CWDS, created_dirs=state.created_dirs)


def extract_subshell_script(name: str, args: list[str]) -> tuple[str, str | None]:
    inner_shell = "powershell" if name in ("pwsh", "powershell") else ("cmd" if name == "cmd" else "bash")
    idx = 0
    while idx < len(args):
        low = args[idx].lower()
        if inner_shell == "bash":
            if low == "-o":
                idx += 2
                continue
            if low.startswith("-") and not low.startswith("--") and "c" in low[1:]:
                return inner_shell, args[idx + 1] if idx + 1 < len(args) else ""
        elif inner_shell == "cmd":
            if low in ("/c", "/k", "//c", "//k"):
                return inner_shell, " ".join(args[idx + 1 :])
        else:
            if low in ("-e", "-ec") or (len(low) >= 4 and "-encodedcommand".startswith(low)):
                return inner_shell, UNKNOWN
            if len(low) >= 2 and "-command".startswith(low):
                return inner_shell, " ".join(args[idx + 1 :])
            if low in _PS_VALUE_FLAGS:
                idx += 2
                continue
            if not low.startswith("-"):
                return inner_shell, " ".join(args[idx:])
        idx += 1
    return inner_shell, None


def handle_bash_assign_builtin(name: str, args: list[str], state: CommandState) -> None:
    if name in ("read", "mapfile", "readarray", "unset"):
        for arg in args:
            if not arg.startswith("-") and arg.isidentifier():
                state.env[arg] = (UNKNOWN,)
        return
    has_tricky_flag = any(a.startswith("-") and a != "--" and a not in ("-x", "-g") for a in args)
    for arg in args:
        if arg.startswith("-"):
            continue
        if not has_tricky_flag and (match := ASSIGN_RE.match(arg)):
            state.env[match.group(1)] = (match.group(2),)
        elif comp := COMPOUND_ASSIGN_RE.match(arg):
            state.env[comp.group(1)] = (UNKNOWN,)
        elif arg.isidentifier():
            state.env[arg] = (UNKNOWN,)


def is_safe_mktemp(tokens: list[Token]) -> bool:
    if len(tokens) != 1 or tokens[0].text != UNKNOWN or len(tokens[0].nested) != 1:
        return False
    parts = [t.text for t in tokenize(tokens[0].nested[0], powershell=False) if not t.operator]
    return bool(parts) and cmd_name(parts[0], powershell=False) == "mktemp" and not any(
        p == "-p" or p.startswith("--tmpdir") for p in parts[1:]
    )


def is_safe_eval_nested(tokens: list[Token]) -> bool:
    if len(tokens) != 2 or tokens[1].text != UNKNOWN or len(tokens[1].nested) != 1:
        return False
    parts = [t.text for t in tokenize(tokens[1].nested[0], powershell=False) if not t.operator]
    return bool(parts) and cmd_name(parts[0], powershell=False) in _SAFE_EVAL_CMDS


def expand_stmt(
    tokens: list[Token],
    state: CommandState,
    *,
    cmd_mode: bool,
    eval_tokens_fn: Callable[[list[Token], CommandState, bool], GuardDecision | None],
) -> tuple[list[str], GuardDecision | None, bool]:
    powershell = state.shell == "powershell"
    words, stdin_script, idx = [], False, 0
    while idx < len(tokens):
        tok = tokens[idx]
        if powershell and tok.operator and tok.text in ("(", "@("):
            end = find_matching_paren(tokens, idx)
            vals, issue = eval_ps_group(tokens[idx + 1 : end], state, eval_tokens_fn, clone_state)
            if issue is not None:
                return [], issue, stdin_script
            words.extend(vals)
            idx = end + 1 + (1 if end + 1 < len(tokens) and not tokens[end + 1].operator and tokens[end + 1].text.startswith(".") else 0)
            continue
        if powershell and tok.operator and tok.text == ",":
            words.append(",")
        elif tok.operator:
            if tok.text in ("<<", "<<<"):
                stdin_script = True
            if tok.text.endswith((">", "<", ">|", ">&", "<&")) and idx + 1 < len(tokens) and not tokens[idx + 1].operator:
                idx += 1
        else:
            var_vals = expand_vars(tok.text, state.env, state.cwds, powershell=powershell, cmd_mode=cmd_mode)
            expanded = [
                part
                for item in var_vals
                for part in ((item.split() or [""]) if (not powershell and tok.unquoted_var and item != UNKNOWN) else (item,))
            ]
            if not powershell and tok.has_brace:
                for item in expanded:
                    words.extend(expand_braces(item))
            else:
                words.extend(expanded)
        idx += 1
    return words, None, stdin_script


def record_created_dirs(args: list[str], state: CommandState) -> None:
    for arg in args:
        if not arg.startswith("-") and UNKNOWN not in arg:
            for cwd in state.cwds:
                if (p := normalize_shell_path(arg, shell="bash", cwd=cwd)) is not None:
                    state.created_dirs.add(p)


def try_safe_mktemp_assign(tokens: list[Token], state: CommandState) -> bool:
    if len(tokens) != 1 or tokens[0].operator:
        return False
    match = ASSIGN_RE.match(tokens[0].text)
    if match is None or not is_safe_mktemp([Token(match.group(2), nested=tokens[0].nested)]):
        return False
    state.env[match.group(1)] = (str(Path(tempfile.gettempdir()) / "__sk8r_mktemp__"),)
    return True


def or_branch_exits(tokens: list[Token], pos: int, *, powershell: bool) -> bool:
    if pos >= len(tokens):
        return False
    if not tokens[pos].operator and tokens[pos].text.lower() == "exit":
        return True
    if not powershell and tokens[pos].operator and tokens[pos].text == "{":
        depth, i, last_cmd = 1, pos + 1, ""
        while i < len(tokens) and depth > 0:
            if tokens[i].operator and tokens[i].text == "{":
                depth += 1
            elif tokens[i].operator and tokens[i].text == "}":
                depth -= 1
            elif depth == 1 and not tokens[i].operator and (i == pos + 1 or (tokens[i - 1].operator and tokens[i - 1].text in (";", "\n", "&&"))):
                last_cmd = tokens[i].text
            i += 1
        return last_cmd == "exit"
    return False
