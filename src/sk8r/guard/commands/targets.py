"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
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
    is_non_fs_provider,
    normalize_shell_path,
    same_path,
    strip_extended_prefix,
)
from sk8r.guard.commands.tokens import UNKNOWN
from sk8r.guard.models import GuardDecision

_GIT_HISTORY_ENTRIES = frozenset({"objects", "refs", "head", "packed-refs", "commondir"})
_GIT_HISTORY_DIRS = ("objects", "refs")
_GIT_HISTORY_FILES = ("HEAD", "packed-refs", "commondir")
GLOB_CHARS = frozenset("*?[")
MAX_WILDCARD_ENTRIES = 10_000


def _stop(reason: str, target: str) -> GuardDecision:
    return GuardDecision(
        allowed=False,
        code="protected_command_target",
        reason=reason,
        next_step="Leave protected project files and Git history untouched, or ask the user to run this command.",
        target_path=target,
    )


def _unclear(reason: str, target: str) -> GuardDecision:
    return GuardDecision(
        allowed=False,
        code="unclear_command_target",
        reason=reason,
        next_step="Write the command again with the full, explicit path.",
        target_path=target,
    )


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
    parts = rel.parts
    if not parts:
        return True
    first = parts[0].casefold()
    return not (len(parts) == 1 and first == "index.lock") and first in _GIT_HISTORY_ENTRIES


def _other_sk8r_project_issue(path: Path, ctx: ProtectedContext, raw: str, *, is_destination: bool) -> GuardDecision | None:
    resolved = path.resolve(strict=False)
    if (not ctx.project_in_temp and is_ancestor(ctx.temp_root, resolved)) or (ctx.project_root is not None and same_path(resolved, ctx.project_root)):
        return None
    if not is_destination and resolved.is_dir() and os.path.lexists(resolved / "sk8r.toml"):
        return _stop(f"`{raw}` is another sk8r project and cannot be deleted or moved.", raw)
    if resolved.name.casefold() == "sk8r.toml" and os.path.lexists(resolved):
        return _stop(f"`{raw}` is another sk8r project's sk8r.toml.", raw)
    for folder in (resolved, *resolved.parents):
        if folder.name.casefold() == ".git" and os.path.lexists(folder.parent / "sk8r.toml"):
            if ctx.project_root is not None and same_path(folder.parent, ctx.project_root):
                return None
            return _stop(f"`{raw}` is part of another sk8r project's Git history.", raw) if _is_git_history_path(resolved, folder) else None
    return None


def _check_exact_path(path: Path, ctx: ProtectedContext, raw: str, *, is_destination: bool) -> GuardDecision | None:
    resolved = path.resolve(strict=False)
    for candidate in ([path] if same_path(resolved, path) else [path, resolved]):
        if not is_destination and is_ancestor(candidate, ctx.home_dir):
            return _stop(f"`{raw}` would delete or move the home folder or a parent of it.", raw)
        if ctx.project_root is not None:
            if not is_destination and is_ancestor(candidate, ctx.project_root):
                return _stop(f"`{raw}` would delete or move the project folder.", raw)
            if any(_is_git_history_path(candidate, gd, is_destination=is_destination) for gd in ctx.git_dirs):
                return _stop(f"`{raw}` targets the project's Git history.", raw)
            for protected in ctx.protected_files:
                if same_path(candidate, protected):
                    return _stop(f"`{raw}` targets the owner-managed file `{protected.name}`.", raw)
            if not is_destination and any(same_path(candidate, h) for h in ctx.protected_holders):
                return _stop(f"`{raw}` holds owner-managed sk8r files.", raw)
        if (other_issue := _other_sk8r_project_issue(candidate, ctx, raw, is_destination=is_destination)) is not None:
            return other_issue
    return None


def _match_seg(name: str, pattern: str) -> bool:
    return fnmatch.fnmatchcase(name.casefold(), pattern.casefold()) if os.name == "nt" else fnmatch.fnmatchcase(name, pattern)


def _norm_anc(ancestor: Path, descendant: Path) -> bool:
    a, d = ancestor.parts, descendant.parts
    if len(a) > len(d):
        return False
    return all(x.casefold() == y.casefold() for x, y in zip(a, d, strict=False)) if os.name == "nt" else d[: len(a)] == a


def _wildcard_matches_path(base: Path, base_resolved: Path, tail: tuple[str, ...], target: Path, *, match_contents: bool = False) -> bool:
    parts = target.parts[len(base_resolved.parts) :] if (_norm_anc(base_resolved, target) and len(target.parts) > len(base_resolved.parts)) else (
        target.parts[len(base.parts) :] if (_norm_anc(base, target) and len(target.parts) > len(base.parts)) else None
    )
    if not parts:
        return False
    if len(tail) <= len(parts):
        return all(_match_seg(parts[i], tail[i]) for i in range(len(tail)))
    return match_contents and all(_match_seg(parts[i], tail[i]) for i in range(len(parts)))


def _wildcard_matches_git_dir(base: Path, base_resolved: Path, tail: tuple[str, ...], git_dir: Path) -> bool:
    if _norm_anc(git_dir, base_resolved) and base_resolved != git_dir and _is_git_history_path(base_resolved, git_dir):
        return True
    if _wildcard_matches_path(base, base_resolved, tail, git_dir):
        return True
    return any(_wildcard_matches_path(base, base_resolved, tail, git_dir / e, match_contents=True) for e in _GIT_HISTORY_DIRS) or any(
        _wildcard_matches_path(base, base_resolved, tail, git_dir / e) for e in _GIT_HISTORY_FILES
    )


def _cached_dir_entries(base: Path, ctx: ProtectedContext) -> tuple[tuple[str, bool, bool], ...] | None:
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


def _check_wildcard(raw: str, *, cwd: Path | None, shell: str, ctx: ProtectedContext) -> GuardDecision | None:
    parts = [p for p in re.split(r"[\\/]", raw) if p]
    first_glob = next((idx for idx, part in enumerate(parts) if any(c in part for c in GLOB_CHARS)), len(parts))
    base = normalize_shell_path((raw[: raw.index(parts[first_glob])] if first_glob < len(parts) else raw) or ".", shell=shell, cwd=cwd)
    if base is None:
        return _unclear(f"The target folder for `{raw}` is not clear.", raw)
    tail = tuple(parts[first_glob:])
    if ".." in tail:
        return _unclear(f"The wildcard target `{raw}` traverses parent folders and is not clear.", raw)
    base_key = str(base)
    base_resolved = ctx.resolve_cache.get(base_key) or ctx.resolve_cache.setdefault(base_key, base.resolve(strict=False))
    if base_resolved == ctx.home_dir and len(tail) == 1 and any(_match_seg(p, tail[0]) for p in (".", "..", ".git", "x")):
        return _stop(f"`{raw}` matches the home folder.", raw)
    if _norm_anc(base_resolved, ctx.home_dir) and _wildcard_matches_path(base, base_resolved, tail, ctx.home_dir):
        return _stop(f"`{raw}` matches the home folder.", raw)
    if ctx.project_root is not None:
        if _norm_anc(base_resolved, ctx.project_root) and _wildcard_matches_path(base, base_resolved, tail, ctx.project_root):
            return _stop(f"`{raw}` matches the project folder.", raw)
        if any(_wildcard_matches_git_dir(base, base_resolved, tail, gd) for gd in ctx.git_dirs):
            return _stop(f"`{raw}` matches the project's Git history.", raw)
        for protected in ctx.protected_files:
            if _wildcard_matches_path(base, base_resolved, tail, protected):
                return _stop(f"`{raw}` matches owner-managed file `{protected.name}`.", raw)
    if (base_other := _other_sk8r_project_issue(base_resolved, ctx, raw, is_destination=True)) is not None:
        return base_other
    entries = _cached_dir_entries(base_resolved, ctx)
    if entries is None:
        return None
    if len(entries) > MAX_WILDCARD_ENTRIES:
        return _unclear(f"The wildcard target `{raw}` matched too many entries to check safely.", raw)
    base_str, pat0 = str(base_resolved), (tail[0].casefold() if os.name == "nt" else tail[0])
    in_temp = not ctx.project_in_temp and _norm_anc(ctx.temp_root, base_resolved)
    for name, is_dir, is_link in entries:
        if not fnmatch.fnmatchcase(name.casefold() if os.name == "nt" else name, pat0):
            continue
        if (not is_dir and not is_link and name.casefold() != "sk8r.toml") or (in_temp and not is_link):
            continue
        child = base_resolved / name
        if len(tail) == 1:
            if not is_link and is_dir:
                if os.path.lexists(os.path.join(base_str, name, "sk8r.toml")) and (ctx.project_root is None or not same_path(child, ctx.project_root)):
                    return _stop(f"`{raw}` is another sk8r project and cannot be deleted or moved.", raw)
            elif (issue := _other_sk8r_project_issue(child, ctx, raw, is_destination=False)) is not None:
                return issue
        elif is_dir and os.path.lexists(os.path.join(base_str, name, "sk8r.toml")):
            rc = child.resolve(strict=False)
            if (
                (ctx.project_root is None or not same_path(rc, ctx.project_root))
                and (ctx.project_in_temp or not _norm_anc(ctx.temp_root, rc))
                and (_wildcard_matches_git_dir(rc, rc, tail[1:], rc / ".git") or _wildcard_matches_path(rc, rc, tail[1:], rc / "sk8r.toml"))
            ):
                return _stop(f"`{raw}` matches another sk8r project's protected files.", raw)
    return None


def evaluate_command_target(
    raw_path: str, *, cwd: Path | None, shell: str, ctx: ProtectedContext, is_destination: bool = False
) -> GuardDecision | None:
    if not raw_path or not raw_path.strip() or (shell == "powershell" and is_non_fs_provider(raw_path)):
        return None
    if UNKNOWN in raw_path:
        segments = re.split(r"[\\/]+", raw_path)
        first_unknown = next(idx for idx, seg in enumerate(segments) if UNKNOWN in seg)
        if first_unknown == 0 or any(seg == ".." for seg in segments[first_unknown:]):
            return _unclear("The command deletes or moves a target whose path is not clear.", raw_path)
        prefix_raw = "/".join(segments[:first_unknown])
        if raw_path.startswith(("/", "\\")) and not prefix_raw.startswith(("/", "\\")):
            prefix_raw = "/" + prefix_raw
        prefix_path = normalize_shell_path(prefix_raw, shell=shell, cwd=cwd)
        return _unclear("The command deletes or moves a target whose path is not clear.", raw_path) if prefix_path is None else _check_exact_path(prefix_path, ctx, prefix_raw, is_destination=False)
    cleaned = strip_extended_prefix(raw_path.strip())
    if any(char in cleaned for char in GLOB_CHARS):
        return _check_wildcard(cleaned, cwd=cwd, shell=shell, ctx=ctx)
    normalized = normalize_shell_path(cleaned, shell=shell, cwd=cwd)
    if normalized is None:
        return _unclear(f"The target `{raw_path}` could not be resolved because the working folder is unknown.", raw_path)
    return _check_exact_path(normalized, ctx, raw_path, is_destination=is_destination)
