"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import fnmatch
import os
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

_MAX_FIND_SCAN = 10_000
_SAFE_FIND_NAMES = frozenset({
    "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".tox", ".nox", ".coverage",
    ".ds_store", "thumbs.db", "node_modules", "dist", "build", ".next", ".turbo", "coverage",
    "*.tsbuildinfo", "*.pyc", "*.pyo", "*.pyd", "*.log", "*.tmp", "*.temp", "*.bak",
    "*.orig", "*.rej", "*.swp", "*.swo", "*.o", "*.obj", "*.class", "*.egg-info", "*.whl",
})


def _find_start_in_git(starts: list[str], state: CommandState) -> bool:
    for start in starts:
        for cwd in state.cwds:
            base = normalize_shell_path(start, shell=state.shell, cwd=cwd)
            if base is None or any(same_path(base, gd) or is_ancestor(gd, base) for gd in state.ctx.git_dirs):
                return True
    return False


def _extract_safe_filter(expr: list[str], *, first_action: int) -> tuple[bool, list[str]]:
    if first_action <= 0 or any(tok in (",", "!", "-not") for tok in expr):
        return False, []
    prefix = expr[:first_action]
    has_type_d = any(prefix[i] == "-type" and i + 1 < len(prefix) and prefix[i + 1] == "d" for i in range(len(prefix)))
    if has_type_d and "-empty" in prefix and not any(tok in ("-o", "-or") for tok in expr):
        return True, []
    if any(tok in ("-o", "-or") for tok in expr[first_action:]):
        return False, []
    branches: list[list[str]] = [[]]
    for tok in prefix:
        branches.append([]) if tok in ("-o", "-or") else branches[-1].append(tok)
    all_names: list[str] = []
    for branch in branches:
        names = [branch[i + 1].casefold() for i in range(len(branch) - 1) if branch[i] in ("-name", "-iname")]
        if not names or not all(name in _SAFE_FIND_NAMES for name in names):
            return False, []
        all_names.extend(names)
    return True, all_names


def _dir_holds_sk8r_project(root_dir: str, budget: list[int]) -> bool:
    stack = [root_dir]
    while stack:
        current = stack.pop()
        if os.path.lexists(os.path.join(current, "sk8r.toml")):
            return True
        try:
            with os.scandir(current) as it:
                for entry in it:
                    budget[0] += 1
                    if budget[0] > _MAX_FIND_SCAN:
                        return True
                    if entry.is_dir(follow_symlinks=False) and entry.name.casefold() != ".git":
                        stack.append(entry.path)
        except OSError:
            continue
    return False


def _safe_names_hit_protected(starts: list[str], patterns: list[str], state: CommandState) -> bool:
    if not patterns:
        return False
    ctx = state.ctx
    protected_paths = [*ctx.protected_holders, *ctx.protected_files, *ctx.git_dirs]
    if ctx.project_root is not None:
        protected_paths.append(ctx.project_root)
    budget = [0]
    for start in starts:
        for cwd in state.cwds:
            base = normalize_shell_path(start, shell=state.shell, cwd=cwd)
            if base is None:
                return True
            base_resolved = base.resolve(strict=False)
            for prot in protected_paths:
                if is_ancestor(base_resolved, prot):
                    try:
                        rel_parts = prot.relative_to(base_resolved).parts
                    except ValueError:
                        rel_parts = ()
                    if any(fnmatch.fnmatchcase(part.casefold(), pat) for part in rel_parts for pat in patterns):
                        return True
            if not base_resolved.is_dir():
                continue
            stack = [str(base_resolved)]
            while stack:
                try:
                    with os.scandir(stack.pop()) as it:
                        for entry in it:
                            budget[0] += 1
                            if budget[0] > _MAX_FIND_SCAN:
                                return True
                            if not entry.is_dir(follow_symlinks=False) or entry.name.casefold() == ".git":
                                continue
                            if any(fnmatch.fnmatchcase(entry.name.casefold(), pat) for pat in patterns):
                                if _dir_holds_sk8r_project(entry.path, budget):
                                    return True
                            else:
                                stack.append(entry.path)
                except OSError:
                    continue
    return False


def check_find(
    args: list[str],
    state: CommandState,
    *,
    eval_script_fn: Callable[[str, CommandState, bool], GuardDecision | None] | None = None,
    dispatch_fn: Callable[[str, list[str], str, CommandState, bool, bool, bool], GuardDecision | None] | None = None,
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
    starts = starts or ["."]
    expr = args[idx:]
    destructive, first_action, exec_extras, pos = False, -1, [], 0
    while pos < len(expr):
        token = expr[pos]
        if token == "-delete":
            destructive, first_action = True, (pos if first_action < 0 else first_action)
        elif token in ("-exec", "-execdir", "-ok", "-okdir") and pos + 1 < len(expr):
            end = pos + 1
            while end < len(expr) and expr[end] not in (";", "+"):
                end += 1
            cmd_words, wrap_issue, chdir_seen = unwrap_command(expr[pos + 1 : end], state, eval_script_fn=eval_script_fn)
            if wrap_issue is not None:
                return wrap_issue
            exec_state = CommandState(state.shell, state.ctx, [None], state.env, state.depth, state.budget) if chdir_seen else state
            if cmd_words:
                inner = cmd_name(cmd_words[0], powershell=False)
                if inner in SHELLS or inner == "eval":
                    if dispatch_fn is not None and (sub_issue := dispatch_fn(inner, cmd_words[1:], "", exec_state, False, False, False)) is not None:
                        return sub_issue
                    destructive, first_action = True, (pos if first_action < 0 else first_action)
                elif inner in BASH_DELETE or inner in BASH_MOVE:
                    destructive, first_action = True, (pos if first_action < 0 else first_action)
                    exec_extras.extend(op for op in cmd_words[1:] if op != "{}" and not op.startswith("-"))
            pos = end
        pos += 1
    if not destructive:
        return None
    if exec_extras and (extra_issue := check_targets(exec_extras, state)) is not None:
        return extra_issue
    is_safe, patterns = _extract_safe_filter(expr, first_action=first_action)
    if is_safe and not _find_start_in_git(starts, state) and not _safe_names_hit_protected(starts, patterns, state):
        return None
    return check_targets(starts, state)
