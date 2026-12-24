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
MAX_WILDCARD_ENTRIES = 500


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
    if same_path(path, git_dir):
        return True
    if not is_destination and is_ancestor(path, git_dir):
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
    if len(parts) == 1 and first == "index.lock":
        return False
    return first in _GIT_HISTORY_ENTRIES


def _other_sk8r_project_issue(path: Path, ctx: ProtectedContext, raw: str, *, is_destination: bool) -> GuardDecision | None:
    resolved = path.resolve(strict=False)
    if (not ctx.project_in_temp and is_ancestor(ctx.temp_root, resolved)) or (
        ctx.project_root is not None and same_path(resolved, ctx.project_root)
    ):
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
    candidates = [path] if same_path(resolved, path) else [path, resolved]
    for candidate in candidates:
        if not is_destination and is_ancestor(candidate, ctx.home_dir):
            return _stop(f"`{raw}` would delete or move the home folder or a parent of it.", raw)
        if ctx.project_root is not None:
            if not is_destination and is_ancestor(candidate, ctx.project_root):
                return _stop(f"`{raw}` would delete or move the project folder.", raw)
            for git_dir in ctx.git_dirs:
                if _is_git_history_path(candidate, git_dir, is_destination=is_destination):
                    return _stop(f"`{raw}` targets the project's Git history.", raw)
            for protected in ctx.protected_files:
                if same_path(candidate, protected):
                    return _stop(f"`{raw}` targets the owner-managed file `{protected.name}`.", raw)
            if not is_destination and any(same_path(candidate, h) for h in ctx.protected_holders):
                return _stop(f"`{raw}` holds owner-managed sk8r files.", raw)
        if (other_issue := _other_sk8r_project_issue(candidate, ctx, raw, is_destination=is_destination)) is not None:
            return other_issue
    return None


def _match_wildcard_segment(name: str, pattern: str) -> bool:
    if os.name == "nt":
        return fnmatch.fnmatchcase(name.casefold(), pattern.casefold())
    return fnmatch.fnmatchcase(name, pattern)


def _rel_parts(base: Path, target: Path) -> tuple[str, ...] | None:
    b_parts, t_parts = base.parts, target.parts
    if len(b_parts) >= len(t_parts):
        return None
    if os.name == "nt":
        if not all(a.casefold() == b.casefold() for a, b in zip(b_parts, t_parts, strict=False)):
            return None
    elif t_parts[: len(b_parts)] != b_parts:
        return None
    return t_parts[len(b_parts) :]


def _wildcard_matches_path(
    base: Path,
    base_resolved: Path,
    tail: tuple[str, ...],
    target: Path,
    *,
    match_contents: bool = False,
) -> bool:
    parts = _rel_parts(base_resolved, target)
    if parts is None:
        parts = _rel_parts(base, target)
    if not parts:
        return False
    if len(tail) <= len(parts):
        return all(_match_wildcard_segment(parts[idx], tail[idx]) for idx in range(len(tail)))
    return match_contents and all(_match_wildcard_segment(parts[idx], tail[idx]) for idx in range(len(parts)))


def _norm_anc(ancestor: Path, descendant: Path) -> bool:
    anc_parts = ancestor.parts
    desc_parts = descendant.parts
    if len(anc_parts) > len(desc_parts):
        return False
    if os.name == "nt":
        return all(a.casefold() == b.casefold() for a, b in zip(anc_parts, desc_parts, strict=False))
    return desc_parts[: len(anc_parts)] == anc_parts


def _wildcard_matches_git_dir(base: Path, base_resolved: Path, tail: tuple[str, ...], git_dir: Path) -> bool:
    if _norm_anc(git_dir, base_resolved) and base_resolved != git_dir and _is_git_history_path(base_resolved, git_dir):
        return True
    if _wildcard_matches_path(base, base_resolved, tail, git_dir):
        return True
    for entry in _GIT_HISTORY_DIRS:
        if _wildcard_matches_path(base, base_resolved, tail, git_dir / entry, match_contents=True):
            return True
    return any(_wildcard_matches_path(base, base_resolved, tail, git_dir / entry) for entry in _GIT_HISTORY_FILES)


def _check_wildcard_home(base: Path, base_resolved: Path, tail: tuple[str, ...], raw: str, home: Path) -> GuardDecision | None:
    if base_resolved == home:
        if len(tail) == 1 and any(_match_wildcard_segment(probe, tail[0]) for probe in (".", "..", ".git", "x")):
            return _stop(f"`{raw}` matches the home folder.", raw)
    elif _norm_anc(base_resolved, home) and _wildcard_matches_path(base, base_resolved, tail, home):
        return _stop(f"`{raw}` matches the home folder.", raw)
    return None


def _cached_dir_entries(base: Path, ctx: ProtectedContext) -> tuple[Path, ...] | None:
    key = str(base)
    if key in ctx.dir_cache:
        return ctx.dir_cache[key]
    if not base.is_dir():
        ctx.dir_cache[key] = None
        return None
    try:
        entries: list[Path] = []
        for count, child in enumerate(base.iterdir()):
            entries.append(child)
            if count >= MAX_WILDCARD_ENTRIES:
                break
        result = tuple(entries)
    except OSError:
        result = None
    ctx.dir_cache[key] = result
    return result


def _check_wildcard(
    raw: str,
    *,
    cwd: Path | None,
    shell: str,
    ctx: ProtectedContext,
) -> GuardDecision | None:
    parts = [p for p in re.split(r"[\\/]", raw) if p]
    first_glob = next(
        (idx for idx, part in enumerate(parts) if any(c in part for c in GLOB_CHARS)),
        len(parts),
    )
    prefix_raw = raw[: raw.index(parts[first_glob])] if first_glob < len(parts) else raw
    base = normalize_shell_path(prefix_raw or ".", shell=shell, cwd=cwd)
    if base is None:
        return _unclear(f"The target folder for `{raw}` is not clear.", raw)
    tail = tuple(parts[first_glob:])
    if ".." in tail:
        return _unclear(f"The wildcard target `{raw}` traverses parent folders and is not clear.", raw)
    base_key = str(base)
    base_resolved = ctx.resolve_cache.get(base_key)
    if base_resolved is None:
        base_resolved = base.resolve(strict=False)
        ctx.resolve_cache[base_key] = base_resolved
    if (home_issue := _check_wildcard_home(base, base_resolved, tail, raw, ctx.home_dir)) is not None:
        return home_issue
    if ctx.project_root is not None:
        if _norm_anc(base_resolved, ctx.project_root) and _wildcard_matches_path(base, base_resolved, tail, ctx.project_root):
            return _stop(f"`{raw}` matches the project folder.", raw)
        for git_dir in ctx.git_dirs:
            if _wildcard_matches_git_dir(base, base_resolved, tail, git_dir):
                return _stop(f"`{raw}` matches the project's Git history.", raw)
        for protected in ctx.protected_files:
            if _wildcard_matches_path(base, base_resolved, tail, protected):
                return _stop(f"`{raw}` matches owner-managed file `{protected.name}`.", raw)
    entries = _cached_dir_entries(base_resolved, ctx)
    if entries is not None:
        if len(entries) > MAX_WILDCARD_ENTRIES:
            return _unclear(f"The wildcard target `{raw}` matched too many entries to check safely.", raw)
        for child in entries:
            if not _match_wildcard_segment(child.name, tail[0]):
                continue
            if len(tail) == 1:
                if (issue := _other_sk8r_project_issue(child, ctx, raw, is_destination=False)) is not None:
                    return issue
            elif child.is_dir() and os.path.lexists(child / "sk8r.toml"):
                resolved_child = child.resolve(strict=False)
                if (
                    (ctx.project_root is None or not same_path(resolved_child, ctx.project_root))
                    and (ctx.project_in_temp or not _norm_anc(ctx.temp_root, resolved_child))
                    and (
                        _wildcard_matches_git_dir(resolved_child, resolved_child, tail[1:], resolved_child / ".git")
                        or _wildcard_matches_path(resolved_child, resolved_child, tail[1:], resolved_child / "sk8r.toml")
                    )
                ):
                    return _stop(f"`{raw}` matches another sk8r project's protected files.", raw)
    return None


def evaluate_command_target(
    raw_path: str,
    *,
    cwd: Path | None,
    shell: str,
    ctx: ProtectedContext,
    is_destination: bool = False,
) -> GuardDecision | None:
    if not raw_path or not raw_path.strip():
        return None
    if shell == "powershell" and is_non_fs_provider(raw_path):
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
        if prefix_path is None:
            return _unclear("The command deletes or moves a target whose path is not clear.", raw_path)
        return _check_exact_path(prefix_path, ctx, prefix_raw, is_destination=False)
    cleaned = strip_extended_prefix(raw_path.strip())
    if any(char in cleaned for char in GLOB_CHARS):
        return _check_wildcard(cleaned, cwd=cwd, shell=shell, ctx=ctx)
    normalized = normalize_shell_path(cleaned, shell=shell, cwd=cwd)
    if normalized is None:
        return _unclear(
            f"The target `{raw_path}` could not be resolved because the working folder is unknown.",
            raw_path,
        )
    return _check_exact_path(normalized, ctx, raw_path, is_destination=is_destination)
