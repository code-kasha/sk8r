"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from collections.abc import Callable

from sk8r.guard.commands.context import is_ancestor, normalize_shell_path, same_path
from sk8r.guard.commands.handlers import (
    BASH_DELETE,
    BASH_MOVE,
    SHELLS,
    CommandState,
    check_targets,
    cmd_name,
)
from sk8r.guard.commands.wrappers import unwrap_command
from sk8r.guard.models import GuardDecision

_SAFE_FIND_NAMES = frozenset(
    {
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".tox",
        ".nox",
        ".coverage",
        ".ds_store",
        "thumbs.db",
        "*.pyc",
        "*.pyo",
        "*.pyd",
        "*.log",
        "*.tmp",
        "*.temp",
        "*.bak",
        "*.orig",
        "*.rej",
        "*.swp",
        "*.swo",
        "*.o",
        "*.obj",
        "*.class",
        "*.egg-info",
        "*.whl",
    }
)


def _find_start_in_git(starts: list[str], state: CommandState) -> bool:
    for start in starts:
        for cwd in state.cwds:
            base = normalize_shell_path(start, shell=state.shell, cwd=cwd)
            if base is None:
                return True
            if any(same_path(base, gd) or is_ancestor(gd, base) for gd in state.ctx.git_dirs):
                return True
    return False


def _expr_has_safe_filter(expr: list[str], *, first_action: int) -> bool:
    if first_action <= 0:
        return False
    prefix = expr[:first_action]
    if any(tok in (",", "!", "-not") for tok in expr):
        return False
    has_type_d = any(prefix[i] == "-type" and i + 1 < len(prefix) and prefix[i + 1] == "d" for i in range(len(prefix)))
    has_empty = "-empty" in prefix
    has_or = any(tok in ("-o", "-or") for tok in expr)
    if has_type_d and has_empty and not has_or:
        return True
    branches: list[list[str]] = [[]]
    for tok in prefix:
        if tok in ("-o", "-or"):
            branches.append([])
        else:
            branches[-1].append(tok)
    if any(tok in ("-o", "-or") for tok in expr[first_action:]):
        return False
    for branch in branches:
        names = [
            branch[i + 1].casefold()
            for i in range(len(branch) - 1)
            if branch[i] in ("-name", "-iname")
        ]
        if not names or not all(name in _SAFE_FIND_NAMES for name in names):
            return False
    return True


def check_find(
    args: list[str],
    state: CommandState,
    *,
    eval_script_fn: Callable[[str, CommandState, bool], GuardDecision | None] | None = None,
    dispatch_fn: Callable[[str, list[str], str, CommandState, bool, bool, bool], GuardDecision | None] | None = None,
) -> GuardDecision | None:
    starts: list[str] = []
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok in ("-H", "-L", "-P") or (tok.startswith("-O") and len(tok) == 3 and tok[2].isdigit()):
            idx += 1
        elif tok == "-D":
            idx += 2
        else:
            break
    while idx < len(args) and not args[idx].startswith(("-", "(", "!")):
        starts.append(args[idx])
        idx += 1
    if not starts:
        starts = ["."]
    expr = args[idx:]
    destructive = False
    first_action = -1
    exec_extras: list[str] = []
    pos = 0
    while pos < len(expr):
        token = expr[pos]
        if token == "-delete":
            destructive = True
            if first_action < 0:
                first_action = pos
        elif token in ("-exec", "-execdir", "-ok", "-okdir") and pos + 1 < len(expr):
            end = pos + 1
            while end < len(expr) and expr[end] not in (";", "+"):
                end += 1
            raw_exec = expr[pos + 1 : end]
            cmd_words, wrap_issue = unwrap_command(raw_exec, state, eval_script_fn=eval_script_fn)
            if wrap_issue is not None:
                return wrap_issue
            if cmd_words:
                inner = cmd_name(cmd_words[0], powershell=False)
                if inner in SHELLS or inner == "eval":
                    if dispatch_fn is not None:
                        sub_issue = dispatch_fn(inner, cmd_words[1:], "", state, False, False, False)
                        if sub_issue is not None:
                            return sub_issue
                    destructive = True
                    if first_action < 0:
                        first_action = pos
                elif inner in BASH_DELETE or inner in BASH_MOVE:
                    destructive = True
                    if first_action < 0:
                        first_action = pos
                    for operand in cmd_words[1:]:
                        if operand != "{}" and not operand.startswith("-"):
                            exec_extras.append(operand)
            pos = end
        pos += 1
    if not destructive:
        return None
    if exec_extras and (extra_issue := check_targets(exec_extras, state)) is not None:
        return extra_issue
    if not _find_start_in_git(starts, state) and _expr_has_safe_filter(expr, first_action=first_action):
        return None
    return check_targets(starts, state)
