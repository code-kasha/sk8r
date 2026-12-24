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
_GLOB_CHARS = frozenset("*?[")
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


def _other_sk8r_project_issue(
    path: Path,
    ctx: ProtectedContext,
    raw: str,
    *,
    is_destination: bool,
) -> GuardDecision | None:
    resolved = path.resolve(strict=False)
    if not ctx.project_in_temp and is_ancestor(ctx.temp_root, resolved):
        return None
    if ctx.project_root is not None and same_path(resolved, ctx.project_root):
        return None
    if not is_destination and resolved.is_dir() and os.path.lexists(resolved / "sk8r.toml"):
        return _stop(f"`{raw}` is another sk8r project and cannot be deleted or moved.", raw)
    if resolved.name.casefold() == "sk8r.toml" and os.path.lexists(resolved):
        return _stop(f"`{raw}` is another sk8r project's sk8r.toml.", raw)
    for folder in (resolved, *resolved.parents):
        if folder.name.casefold() == ".git" and os.path.lexists(folder.parent / "sk8r.toml"):
            if ctx.project_root is not None and same_path(folder.parent, ctx.project_root):
                return None
            if _is_git_history_path(resolved, folder):
                return _stop(f"`{raw}` is part of another sk8r project's Git history.", raw)
            return None
    return None


def _check_exact_path(
    path: Path,
    ctx: ProtectedContext,
    raw: str,
    *,
    is_destination: bool,
) -> GuardDecision | None:
    candidates = [path]
    resolved = path.resolve(strict=False)
    if not same_path(resolved, path):
        candidates.append(resolved)
    for candidate in candidates:
        if not is_destination and is_ancestor(candidate, Path.home().resolve(strict=False)):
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
            if not is_destination:
                for holder in ctx.protected_holders:
                    if same_path(candidate, holder):
                        return _stop(f"`{raw}` holds owner-managed sk8r files.", raw)
        other_issue = _other_sk8r_project_issue(candidate, ctx, raw, is_destination=is_destination)
        if other_issue is not None:
            return other_issue
    return None


def _match_wildcard_segment(name: str, pattern: str) -> bool:
    if os.name == "nt":
        return fnmatch.fnmatchcase(name.casefold(), pattern.casefold())
    return fnmatch.fnmatchcase(name, pattern)


def _wildcard_matches_path(base: Path, tail: tuple[str, ...], target: Path) -> bool:
    for candidate in (target, target.resolve(strict=False)):
        try:
            rel = candidate.relative_to(base.resolve(strict=False))
        except ValueError:
            try:
                rel = candidate.relative_to(base)
            except ValueError:
                continue
        parts = rel.parts
        if not parts:
            continue
        if len(tail) == 1:
            if _match_wildcard_segment(parts[0], tail[0]):
                return True
        elif len(parts) >= len(tail) and all(
            _match_wildcard_segment(parts[idx], tail[idx]) for idx in range(len(tail))
        ):
            return True
    return False


def _check_wildcard(
    raw: str,
    *,
    cwd: Path | None,
    shell: str,
    ctx: ProtectedContext,
) -> GuardDecision | None:
    parts = [p for p in re.split(r"[\\/]", raw) if p]
    first_glob = next(
        (idx for idx, part in enumerate(parts) if any(c in part for c in _GLOB_CHARS)),
        len(parts),
    )
    prefix_raw = raw[: raw.index(parts[first_glob])] if first_glob < len(parts) else raw
    base = normalize_shell_path(prefix_raw or ".", shell=shell, cwd=cwd)
    if base is None:
        return _unclear(f"The target folder for `{raw}` is not clear.", raw)
    tail = tuple(parts[first_glob:])
    if ".." in tail:
        return _unclear(f"The wildcard target `{raw}` traverses parent folders and is not clear.", raw)
    if ctx.project_root is not None:
        if (same_path(base, ctx.project_root) or is_ancestor(base, ctx.project_root)) and _wildcard_matches_path(
            base, tail, ctx.project_root
        ):
            return _stop(f"`{raw}` matches the project folder.", raw)
        for git_dir in ctx.git_dirs:
            if same_path(base, git_dir):
                for entry in ("objects", "refs", "HEAD", "packed-refs"):
                    if _wildcard_matches_path(base, tail, git_dir / entry):
                        return _stop(f"`{raw}` matches the project's Git history.", raw)
            elif (is_ancestor(git_dir, base) and _is_git_history_path(base, git_dir)) or _wildcard_matches_path(
                base, tail, git_dir
            ):
                return _stop(f"`{raw}` matches the project's Git history.", raw)
        for protected in ctx.protected_files:
            if _wildcard_matches_path(base, tail, protected):
                return _stop(f"`{raw}` matches owner-managed file `{protected.name}`.", raw)
    if base.is_dir():
        try:
            for count, child in enumerate(base.iterdir()):
                if count >= MAX_WILDCARD_ENTRIES:
                    break
                if not _match_wildcard_segment(child.name, tail[0]):
                    continue
                if len(tail) == 1:
                    issue = _other_sk8r_project_issue(child, ctx, raw, is_destination=False)
                    if issue is not None:
                        return issue
                elif child.is_dir() and os.path.lexists(child / "sk8r.toml"):
                    resolved_child = child.resolve(strict=False)
                    if (ctx.project_root is None or not same_path(resolved_child, ctx.project_root)) and (
                        ctx.project_in_temp or not is_ancestor(ctx.temp_root, resolved_child)
                    ):
                        for target in (resolved_child / ".git", resolved_child / "sk8r.toml"):
                            if _wildcard_matches_path(resolved_child, tail[1:], target):
                                return _stop(f"`{raw}` matches another sk8r project's protected files.", raw)
        except OSError:
            pass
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
    if any(char in cleaned for char in _GLOB_CHARS):
        return _check_wildcard(cleaned, cwd=cwd, shell=shell, ctx=ctx)
    normalized = normalize_shell_path(cleaned, shell=shell, cwd=cwd)
    if normalized is None:
        return _unclear(
            f"The target `{raw_path}` could not be resolved because the working folder is unknown.",
            raw_path,
        )
    return _check_exact_path(normalized, ctx, raw_path, is_destination=is_destination)
