"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6, Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-29
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path

from sk8r.guard.commands.context import (
    ProtectedContext,
    is_ancestor,
    is_device_path,
    is_non_fs_provider,
    normalize_shell_path,
    parts_ancestor,
    plain_path_text,
    same_path,
)
from sk8r.guard.commands.decisions import stop_decision, unclear_decision, unclear_folder_decision
from sk8r.guard.commands.nested import NestedSearchLimitError, expand_wildcard, find_nested_project
from sk8r.guard.commands.tokens import UNKNOWN
from sk8r.guard.models import GuardDecision

_GIT_HISTORY_ENTRIES = frozenset({"objects", "refs", "head", "packed-refs", "commondir"})
_GIT_HISTORY_DIRS = ("objects", "refs")
_GIT_HISTORY_FILES = ("HEAD", "packed-refs", "commondir")
GLOB_CHARS = frozenset("*?[")
MAX_WILDCARD_ENTRIES = 10_000


def _is_git_history_path(path: Path, git_dir: Path, *, is_destination: bool = False) -> bool:
    if same_path(path, git_dir) or (not is_destination and is_ancestor(path, git_dir)):
        return True
    if not is_ancestor(git_dir, path):
        return False
    try:
        rel = path.relative_to(git_dir)
    except ValueError:
        try:
            rel = path.resolve(strict=False).relative_to(git_dir.resolve(strict=False))
        except ValueError:
            return False
    if not rel.parts:
        return True
    first = rel.parts[0].casefold()
    return not (len(rel.parts) == 1 and first == "index.lock") and first in _GIT_HISTORY_ENTRIES


def _other_sk8r_project_issue(
    path: Path, ctx: ProtectedContext, raw: str, *, is_destination: bool
) -> GuardDecision | None:
    resolved = path.resolve(strict=False)
    if (not ctx.project_in_temp and is_ancestor(ctx.temp_root, resolved)) or (
        ctx.project_root is not None and same_path(resolved, ctx.project_root)
    ):
        return None
    if not is_destination and resolved.is_dir() and os.path.lexists(resolved / "sk8r.toml"):
        return stop_decision(f"`{raw}` is another sk8r project and cannot be deleted or moved.", raw, rule="other_project")
    if resolved.name.casefold() == "sk8r.toml" and os.path.lexists(resolved):
        return stop_decision(f"`{raw}` is another sk8r project's sk8r.toml.", raw, rule="other_project")
    for folder in (resolved, *resolved.parents):
        if folder.name.casefold() == ".git" and os.path.lexists(folder.parent / "sk8r.toml"):
            if ctx.project_root is not None and same_path(folder.parent, ctx.project_root):
                return None
            if _is_git_history_path(resolved, folder):
                return stop_decision(f"`{raw}` is part of another sk8r project's Git history.", raw, rule="other_project")
            return None
    return None


def _too_large_decision(raw: str) -> GuardDecision:
    return unclear_decision(f"`{raw}` holds too many files to check for other sk8r projects.", raw, step="Delete smaller folders inside it one at a time, or ask the user to run this command.")


def _guard_path_issue(path: Path, ctx: ProtectedContext, raw: str) -> GuardDecision | None:
    if ctx.is_guard_path is None or ctx.project_root is None or not path.is_relative_to(ctx.project_root):
        return None
    name = path.relative_to(ctx.project_root).as_posix()
    if name == "." or not ctx.is_guard_path(name):
        return None
    return stop_decision(f"`{raw}` targets `{name}`, which can switch off a sk8r guard.", raw, rule="guard_file")


def _prot_rule(prot: Path, ctx: ProtectedContext) -> str:
    return "guard_file" if _guard_path_issue(prot, ctx, "") is not None else "owner_managed"

def _nested_project_issue(folder: Path, ctx: ProtectedContext, raw: str) -> GuardDecision | None:
    try:
        found = find_nested_project(folder, ctx)
    except NestedSearchLimitError:
        return _too_large_decision(raw)
    if found is None:
        return None
    return stop_decision(f"`{raw}` holds another sk8r project (`{found}`) and cannot be deleted or moved.", raw, rule="other_project")


def _wildcard_entries_issue(
    base: Path, tail: tuple[str, ...], ctx: ProtectedContext, raw: str
) -> GuardDecision | None:
    def list_folder(folder: Path) -> tuple[tuple[str, bool, bool], ...]:
        entries = cached_dir_entries(folder, ctx) or ()
        if len(entries) > MAX_WILDCARD_ENTRIES:
            raise NestedSearchLimitError
        return entries

    try:
        found = expand_wildcard(base, tail, ctx, list_folder=list_folder, matches=match_seg)
    except NestedSearchLimitError:
        return _too_large_decision(raw)
    for path, is_dir, is_link in found:
        issue = _guard_path_issue(path, ctx, raw)
        if issue is None and is_dir and not is_link:
            issue = _nested_project_issue(path, ctx, raw)
        if issue is not None:
            return issue
    return None


def _check_exact_path(
    path: Path, ctx: ProtectedContext, raw: str, *, is_destination: bool
) -> GuardDecision | None:
    resolved = path.resolve(strict=False)
    for cand in ([path] if same_path(resolved, path) else [path, resolved]):
        if not is_destination and is_ancestor(cand, ctx.home_dir):
            return stop_decision(f"`{raw}` would delete or move the home folder or a parent of it.", raw, rule="home_folder")
        if ctx.project_root is not None:
            if not is_destination and is_ancestor(cand, ctx.project_root):
                return stop_decision(f"`{raw}` would delete or move the project folder.", raw, rule="project_folder")
            if any(_is_git_history_path(cand, gd, is_destination=is_destination) for gd in ctx.git_dirs):
                return stop_decision(f"`{raw}` targets the project's Git history.", raw, rule="git_history")
            if (guard := _guard_path_issue(cand, ctx, raw)):
                return guard
            for prot in ctx.protected_files:
                if same_path(cand, prot):
                    return stop_decision(f"`{raw}` targets the owner-managed file `{prot.name}`.", raw, rule=_prot_rule(prot, ctx))
            if not is_destination and any(same_path(cand, h) for h in ctx.protected_holders):
                rule = "owner_managed" if any(is_ancestor(cand, p) and _prot_rule(p, ctx) == "owner_managed" for p in ctx.protected_files) else "guard_file"
                return stop_decision(f"`{raw}` holds owner-managed sk8r files.", raw, rule=rule)
        if (other := _other_sk8r_project_issue(cand, ctx, raw, is_destination=is_destination)):
            return other
    return None if is_destination else _nested_project_issue(resolved, ctx, raw)


def match_seg(name: str, pattern: str) -> bool:
    pattern = pattern.replace("[^", "[!")
    if os.name == "nt":
        return fnmatch.fnmatchcase(name.casefold(), pattern.casefold())
    return fnmatch.fnmatchcase(name, pattern)


def _wildcard_matches_path(
    base: Path, base_res: Path, tail: tuple[str, ...], target: Path, *, match_contents: bool = False
) -> bool:
    parts: tuple[str, ...] | None = None
    if parts_ancestor(base_res, target) and len(target.parts) > len(base_res.parts):
        parts = target.parts[len(base_res.parts) :]
    elif parts_ancestor(base, target) and len(target.parts) > len(base.parts):
        parts = target.parts[len(base.parts) :]
    if not parts:
        return False
    if len(tail) <= len(parts):
        return all(match_seg(parts[i], tail[i]) for i in range(len(tail)))
    return match_contents and all(match_seg(parts[i], tail[i]) for i in range(len(parts)))


def _wildcard_matches_git_dir(
    base: Path, base_res: Path, tail: tuple[str, ...], git_dir: Path
) -> bool:
    if parts_ancestor(git_dir, base_res) and base_res != git_dir and _is_git_history_path(base_res, git_dir):
        return True
    if _wildcard_matches_path(base, base_res, tail, git_dir):
        return True
    return any(
        _wildcard_matches_path(base, base_res, tail, git_dir / e, match_contents=True) for e in _GIT_HISTORY_DIRS
    ) or any(_wildcard_matches_path(base, base_res, tail, git_dir / e) for e in _GIT_HISTORY_FILES)


def cached_dir_entries(base: Path, ctx: ProtectedContext) -> tuple[tuple[str, bool, bool], ...] | None:
    key = str(base)
    if key in ctx.dir_cache:
        return ctx.dir_cache[key]
    if not base.is_dir():
        ctx.dir_cache[key] = None
        return None
    try:
        entries: list[tuple[str, bool, bool]] = []
        with os.scandir(base) as it:
            for count, entry in enumerate(it):
                entries.append((entry.name, entry.is_dir(follow_symlinks=True), entry.is_symlink()))
                if count >= MAX_WILDCARD_ENTRIES:
                    break
        result: tuple[tuple[str, bool, bool], ...] | None = tuple(entries)
    except OSError:
        result = None
    ctx.dir_cache[key] = result
    return result


def _check_wildcard(
    raw: str, *, cwd: Path | None, shell: str, ctx: ProtectedContext
) -> GuardDecision | None:
    parts = [p for p in re.split(r"[\\/]", raw) if p]
    first = next((i for i, p in enumerate(parts) if any(c in p for c in GLOB_CHARS)), len(parts))
    base = normalize_shell_path(
        (raw[: raw.index(parts[first])] if first < len(parts) else raw) or ".", shell=shell, cwd=cwd
    )
    if base is None:
        return unclear_folder_decision(raw, shell=shell)
    tail = tuple(parts[first:])
    if ".." in tail:
        return unclear_decision(f"The wildcard target `{raw}` traverses parent folders and is not clear.", raw)
    base_res = ctx.resolve_cache.get(str(base)) or ctx.resolve_cache.setdefault(
        str(base), base.resolve(strict=False)
    )
    home_star = base_res == ctx.home_dir and len(tail) == 1 and any(
        match_seg(p, tail[0]) for p in (".", "..", ".git", "x")
    )
    if home_star or (
        parts_ancestor(base_res, ctx.home_dir)
        and _wildcard_matches_path(base, base_res, tail, ctx.home_dir)
    ):
        return stop_decision(f"`{raw}` matches the home folder.", raw, rule="home_folder")
    if ctx.project_root is not None:
        if parts_ancestor(base_res, ctx.project_root) and _wildcard_matches_path(
            base, base_res, tail, ctx.project_root
        ):
            return stop_decision(f"`{raw}` matches the project folder.", raw, rule="project_folder")
        if any(_wildcard_matches_git_dir(base, base_res, tail, gd) for gd in ctx.git_dirs):
            return stop_decision(f"`{raw}` matches the project's Git history.", raw, rule="git_history")
        for prot in ctx.protected_files:
            if _wildcard_matches_path(base, base_res, tail, prot):
                return stop_decision(f"`{raw}` matches owner-managed file `{prot.name}`.", raw, rule=_prot_rule(prot, ctx))
    if (base_other := _other_sk8r_project_issue(base_res, ctx, raw, is_destination=True)):
        return base_other
    entries = cached_dir_entries(base_res, ctx)
    if entries is None:
        return None
    if len(entries) > MAX_WILDCARD_ENTRIES:
        return unclear_decision(f"The wildcard target `{raw}` matched too many entries to check safely.", raw)
    base_str = str(base_res)
    in_temp = not ctx.project_in_temp and parts_ancestor(ctx.temp_root, base_res)
    for name, is_dir, is_link in entries:
        if not match_seg(name, tail[0]):
            continue
        if (not is_dir and not is_link and name.casefold() != "sk8r.toml") or (in_temp and not is_link):
            continue
        child = base_res / name
        has_policy = is_dir and os.path.lexists(os.path.join(base_str, name, "sk8r.toml"))
        if len(tail) == 1:
            if not is_link and is_dir:
                if has_policy and (ctx.project_root is None or not same_path(child, ctx.project_root)):
                    return stop_decision(f"`{raw}` is another sk8r project and cannot be deleted or moved.", raw, rule="other_project")
            elif (issue := _other_sk8r_project_issue(child, ctx, raw, is_destination=False)):
                return issue
        elif has_policy:
            rc = child.resolve(strict=False)
            other_proj = ctx.project_root is None or not same_path(rc, ctx.project_root)
            in_scope = ctx.project_in_temp or not parts_ancestor(ctx.temp_root, rc)
            if other_proj and in_scope and (
                _wildcard_matches_git_dir(rc, rc, tail[1:], rc / ".git")
                or _wildcard_matches_path(rc, rc, tail[1:], rc / "sk8r.toml")
            ):
                return stop_decision(f"`{raw}` matches another sk8r project's protected files.", raw, rule="other_project")
    return _wildcard_entries_issue(base_res, tail, ctx, raw)


def evaluate_command_target(
    raw_path: str, *, cwd: Path | None, shell: str, ctx: ProtectedContext, is_destination: bool = False
) -> GuardDecision | None:
    if not raw_path or not raw_path.strip() or (shell == "powershell" and is_non_fs_provider(raw_path)):
        return None
    if is_device_path(raw_path, shell=shell):
        return unclear_decision("The command names a drive in a way sk8r can't check. Use the usual path.", raw_path)
    if UNKNOWN in raw_path:
        segments = re.split(r"[\\/]+", raw_path)
        first = next(idx for idx, seg in enumerate(segments) if UNKNOWN in seg)
        if first == 0 or any(seg == ".." for seg in segments[first:]):
            return unclear_decision("The command deletes or moves a target whose path is not clear.", raw_path)
        prefix_raw = "/".join(segments[:first])
        if raw_path.startswith(("/", "\\")) and not prefix_raw.startswith(("/", "\\")):
            prefix_raw = "/" + prefix_raw
        prefix_path = normalize_shell_path(prefix_raw, shell=shell, cwd=cwd)
        if prefix_path is None:
            return unclear_folder_decision(raw_path, shell=shell)
        return _check_exact_path(prefix_path, ctx, prefix_raw, is_destination=False)
    if any(char in (cleaned := plain_path_text(raw_path, shell=shell)) for char in GLOB_CHARS):
        return _check_wildcard(cleaned, cwd=cwd, shell=shell, ctx=ctx)
    normalized = normalize_shell_path(cleaned, shell=shell, cwd=cwd)
    if normalized is None:
        return unclear_folder_decision(raw_path, shell=shell)
    return _check_exact_path(normalized, ctx, raw_path, is_destination=is_destination)
