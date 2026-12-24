"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import fnmatch
import os

from sk8r.guard.commands.context import is_ancestor, normalize_shell_path, same_path
from sk8r.guard.commands.handlers import (
    BASH_DELETE,
    BASH_MOVE,
    CommandState,
    check_targets,
    cmd_name,
)
from sk8r.guard.commands.targets import MAX_WILDCARD_ENTRIES
from sk8r.guard.commands.tokens import UNKNOWN
from sk8r.guard.models import GuardDecision

_GIT_NAMES = frozenset({".git", "objects", "refs", "head", "packed-refs", "commondir"})


def _name_pattern_is_safe(
    pattern: str,
    *,
    case_insensitive: bool,
    starts: list[str],
    state: CommandState,
) -> bool:
    if not pattern or UNKNOWN in pattern or "/" in pattern or "\\" in pattern or pattern in (".", ".."):
        return False
    fold = case_insensitive or os.name == "nt"
    pat = pattern.casefold() if fold else pattern
    protected: set[str] = set(_GIT_NAMES) | {"sk8r.toml"}
    if state.ctx.project_root is not None:
        protected.add(state.ctx.project_root.name)
    for item in (*state.ctx.protected_files, *state.ctx.protected_holders):
        if item.name:
            protected.add(item.name)
    for start in starts:
        for cwd in state.cwds:
            base = normalize_shell_path(start, shell=state.shell, cwd=cwd)
            if base is None or not base.is_dir():
                continue
            try:
                for count, child in enumerate(base.iterdir()):
                    if count >= MAX_WILDCARD_ENTRIES:
                        break
                    if child.is_dir() and os.path.lexists(child / "sk8r.toml"):
                        protected.add(child.name)
            except OSError:
                pass
    return not any(fnmatch.fnmatchcase(name.casefold() if fold else name, pat) for name in protected)


def _find_start_in_git(starts: list[str], state: CommandState) -> bool:
    for start in starts:
        for cwd in state.cwds:
            base = normalize_shell_path(start, shell=state.shell, cwd=cwd)
            if base is None:
                return True
            if any(same_path(base, gd) or is_ancestor(gd, base) for gd in state.ctx.git_dirs):
                return True
    return False


def check_find(args: list[str], state: CommandState) -> GuardDecision | None:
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
    destructive, has_or_or_not = False, False
    name_filters: list[tuple[str, bool]] = []
    exec_extras: list[str] = []
    while idx < len(args):
        token = args[idx]
        if token in ("-o", "-or", "!", "-not"):
            has_or_or_not = True
        elif token in ("-name", "-iname") and idx + 1 < len(args):
            name_filters.append((args[idx + 1], token == "-iname"))
            idx += 1
        elif token == "-delete":
            destructive = True
        elif token in ("-exec", "-execdir", "-ok", "-okdir") and idx + 1 < len(args):
            inner = cmd_name(args[idx + 1], powershell=False)
            end = idx + 2
            while end < len(args) and args[end] not in (";", "+"):
                end += 1
            if inner in BASH_DELETE or inner in BASH_MOVE:
                destructive = True
                for operand in args[idx + 2 : end]:
                    if operand != "{}" and not operand.startswith("-"):
                        exec_extras.append(operand)
            idx = end
        idx += 1
    if not destructive:
        return None
    if exec_extras and (extra_issue := check_targets(exec_extras, state)) is not None:
        return extra_issue
    if (
        name_filters
        and not has_or_or_not
        and not _find_start_in_git(starts, state)
        and any(_name_pattern_is_safe(p, case_insensitive=ci, starts=starts, state=state) for p, ci in name_filters)
    ):
        return None
    return check_targets(starts, state)
