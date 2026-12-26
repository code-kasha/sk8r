"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Callable
from dataclasses import replace

from sk8r.guard.commands import git_handler, nested
from sk8r.guard.commands.context import is_ancestor, normalize_shell_path, same_path
from sk8r.guard.commands.decisions import unclear_decision
from sk8r.guard.commands.handlers import (
    BASH_DELETE,
    BASH_MOVE,
    SHELLS,
    CommandState,
    check_bash_mv,
    check_targets,
    cmd_name,
)
from sk8r.guard.commands.wrappers import unwrap_command
from sk8r.guard.models import GuardDecision

_FIND_EXEC_FLAGS = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
FIND_ACTIONS = frozenset({"-delete"}) | _FIND_EXEC_FLAGS
_NARROW_SEARCH = (
    "Name the folder to search instead of the whole project, for example `find build -name '*.snap' -delete`."
)
_SAFE_FIND_NAMES = frozenset({
    "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".tox", ".nox",
    ".coverage", ".ds_store", "thumbs.db", "node_modules", "dist", "build", ".next",
    ".turbo", "coverage", "*.tsbuildinfo", "*.pyc", "*.pyo", "*.pyd", "*.log",
    "*.tmp", "*.temp", "*.bak", "*.orig", "*.rej", "*.swp", "*.swo", "*.o",
    "*.obj", "*.class", "*.egg-info", "*.whl",
})


def _extract_safe_filter(expr: list[str], *, first_action: int) -> tuple[bool, list[str]]:
    if first_action <= 0 or any(tok in (",", "!", "-not") for tok in expr):
        return False, []
    prefix = expr[:first_action]
    has_type_d = any(
        prefix[i] == "-type" and i + 1 < len(prefix) and prefix[i + 1] == "d"
        for i in range(len(prefix))
    )
    if has_type_d and "-empty" in prefix and not any(tok in ("-o", "-or") for tok in expr):
        return True, []
    if any(tok in ("-o", "-or") for tok in expr[first_action:]):
        return False, []
    branches: list[list[str]] = [[]]
    for tok in prefix:
        branches.append([]) if tok in ("-o", "-or") else branches[-1].append(tok)
    all_names: list[str] = []
    for branch in branches:
        if branch and branch[-1] == "-prune" and branch is not branches[-1]:
            continue
        names = [
            branch[i + 1].casefold()
            for i in range(len(branch) - 1)
            if branch[i] in ("-name", "-iname")
        ]
        if not names or not all(name in _SAFE_FIND_NAMES for name in names):
            return False, []
        all_names.extend(names)
    return True, all_names


def _safe_filter_hits_protected(starts: list[str], patterns: list[str], state: CommandState) -> bool:
    ctx = state.ctx
    protected = [*ctx.protected_holders, *ctx.protected_files, *ctx.git_dirs]
    if ctx.project_root is not None:
        protected.append(ctx.project_root)
    for start in starts:
        for cwd in state.cwds:
            base = normalize_shell_path(start, shell=state.shell, cwd=cwd)
            if base is None or any(same_path(base, gd) or is_ancestor(gd, base) for gd in ctx.git_dirs):
                return True
            if not patterns:
                continue
            base_res = base.resolve(strict=False)
            for prot in protected:
                if is_ancestor(base_res, prot):
                    try:
                        rel_parts = prot.relative_to(base_res).parts
                    except ValueError:
                        rel_parts = ()
                    if any(fnmatch.fnmatchcase(p.casefold(), pat) for p in rel_parts for pat in patterns):
                        return True
            if not base_res.is_dir():
                continue
            stack: list[tuple[str, bool]] = [(str(base_res), False)]
            while stack:
                current, matched = stack.pop()
                if matched and os.path.lexists(os.path.join(current, "sk8r.toml")):
                    return True
                try:
                    with os.scandir(current) as it:
                        for entry in it:
                            ctx.nested_count[0] += 1
                            if ctx.nested_count[0] > nested.MAX_NESTED_ENTRIES:
                                raise nested.NestedSearchLimitError
                            if (
                                entry.name.casefold() in nested.PACKAGE_FOLDERS
                                or not entry.is_dir(follow_symlinks=False)
                            ):
                                continue
                            hit = matched or any(
                                fnmatch.fnmatchcase(entry.name.casefold(), pat) for pat in patterns
                            )
                            stack.append((entry.path, hit))
                except OSError:
                    continue
    return False


def check_find(
    args: list[str],
    state: CommandState,
    *,
    eval_script_fn: Callable[[str, CommandState, bool], GuardDecision | None] | None = None,
    dispatch_fn: Callable[[str, list[str], CommandState, bool, bool, bool], GuardDecision | None]
    | None = None,
) -> GuardDecision | None:
    starts, idx = [], 0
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
    starts, expr = starts or ["."], args[idx:]
    destructive, first_action, pos = False, -1, 0
    while pos < len(expr):
        token = expr[pos]
        if token == "-delete":
            destructive, first_action = True, (pos if first_action < 0 else first_action)
        elif token in _FIND_EXEC_FLAGS and pos + 1 < len(expr):
            end = pos + 1
            while end < len(expr) and expr[end] not in (";", "+"):
                end += 1
            state = replace(state, prefix=())
            cmd_words, wrap_issue, chdir_seen = unwrap_command(
                expr[pos + 1 : end], state, eval_script_fn=eval_script_fn
            )
            if wrap_issue is not None:
                return wrap_issue
            folders = [None] if chdir_seen or token in ("-execdir", "-okdir") else state.cwds
            exec_state = replace(state, cwds=folders)
            if cmd_words:
                inner = cmd_name(cmd_words[0], powershell=False)
                deletes = inner in BASH_DELETE or inner in BASH_MOVE
                extras = [op for op in cmd_words[1:] if not op.startswith("{}") or ".." in op]
                if inner in BASH_MOVE and (issue := check_bash_mv(extras, exec_state)) is not None:
                    return issue
                if inner in BASH_DELETE and (
                    issue := check_targets([op for op in extras if not op.startswith("-")], exec_state)
                ):
                    return issue
                if not deletes and dispatch_fn is not None and (
                    issue := dispatch_fn(inner, cmd_words[1:], exec_state, False, False, False)
                ):
                    return issue
                if (
                    deletes
                    or inner in SHELLS
                    or inner == "eval"
                    or (inner in git_handler.GIT_COMMANDS and git_handler.is_risky_git(cmd_words[1:]))
                ):
                    destructive, first_action = True, (pos if first_action < 0 else first_action)
            pos = end
        pos += 1
    if not destructive:
        return None
    is_safe, patterns = _extract_safe_filter(expr, first_action=first_action)
    try:
        if is_safe and not _safe_filter_hits_protected(starts, patterns, state):
            return None
    except nested.NestedSearchLimitError:
        return unclear_decision("The folder to search holds too many files to check.", step=_NARROW_SEARCH)
    issue = check_targets(starts, state)
    if issue is not None and any(tok in ("-name", "-iname") for tok in expr):
        return replace(issue, next_step=_NARROW_SEARCH)
    return issue
