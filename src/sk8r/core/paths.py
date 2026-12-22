"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/paths.md
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from sk8r.core.errors import SymlinkRefusedError, UnsafePathError

_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def validate_relative_path(raw: str, *, allow_git_dir: bool = False) -> str:
    if not raw or not raw.strip():
        raise UnsafePathError("Path is empty.", message_id="core.06j")
    if "\x00" in raw:
        raise UnsafePathError("Path contains a NUL character.", message_id="core.06j")
    if "\\" in raw:
        raise UnsafePathError("Use forward slashes (/), not backslashes.", message_id="core.06j")
    if raw.startswith("/") or _WINDOWS_DRIVE_RE.match(raw):
        raise UnsafePathError("Path should be inside the project, not an absolute or drive path.", message_id="core.06j")
    cleaned: list[str] = []
    for part in raw.split("/"):
        if part in ("", "."):
            raise UnsafePathError(f"Path `{raw}` has an empty or dot segment.", message_id="core.06j")
        if part == "..":
            raise UnsafePathError("Path can't contain `..`.", message_id="core.06j")
        cleaned.append(part)
    if not allow_git_dir and any(part.lower() == ".git" for part in cleaned):
        raise UnsafePathError("Path can't point inside `.git`.", message_id="core.06j")
    return "/".join(cleaned)


def validate_glob_pattern(raw: str) -> str:
    normalized = validate_relative_path(raw, allow_git_dir=False)
    for part in normalized.split("/"):
        if "**" in part and part != "**":
            raise UnsafePathError(
                "`**` should be a whole part, such as `src/**` or `**/*.pem`.",
                message_id="core.06k",
            )
    return normalized


def is_link_or_reparse(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
        return bool(getattr(st, "st_file_attributes", 0) & 0x0400)
    except OSError:
        return False


def is_inside_worktree(project_root: Path, candidate: Path) -> bool:
    root = Path(project_root).resolve(strict=False)
    target = Path(candidate).resolve(strict=False)
    try:
        rel = target.relative_to(root)
    except ValueError:
        return False
    return not any(part.lower() == ".git" for part in rel.parts)


def assert_no_links_within(root: Path, target: Path, *, check_target: bool = True) -> None:
    resolved_root = root.resolve(strict=False)
    try:
        rel = target.relative_to(root)
    except ValueError:
        try:
            rel = target.relative_to(resolved_root)
            root = resolved_root
        except ValueError as exc:
            raise UnsafePathError(f"`{target}` is outside `{root}`.", message_id="core.06j") from exc

    current = root
    parts = rel.parts
    limit = len(parts) if check_target else max(0, len(parts) - 1)
    for part in parts[:limit]:
        current = current / part
        if is_link_or_reparse(current):
            raise SymlinkRefusedError(
                f"sk8r: `{current}` is a link, and sk8r doesn't write through links. Replace it with a regular file first.",
                message_id="core.09a",
            )


def resolve_project_path(
    root: Path,
    relative_path: str,
    *,
    allow_git_dir: bool = False,
    check_target_symlink: bool = True,
) -> Path:
    normalized = validate_relative_path(relative_path, allow_git_dir=allow_git_dir)
    resolved_root = Path(root).resolve(strict=False)
    candidate = resolved_root.joinpath(*normalized.split("/"))
    assert_no_links_within(resolved_root, candidate, check_target=check_target_symlink)
    resolved_candidate = candidate.resolve(strict=False)
    try:
        resolved_candidate.relative_to(resolved_root)
    except ValueError as exc:
        raise UnsafePathError(
            f"Path `{relative_path}` leads outside the project through a link.",
            message_id="core.06j",
        ) from exc
    return candidate


def resolve_relative_posix(root: Path, target: Path) -> str:
    resolved_root = Path(root).resolve(strict=False)
    resolved_target = Path(target).resolve(strict=False)
    try:
        rel = resolved_target.relative_to(resolved_root)
    except ValueError as exc:
        raise UnsafePathError(f"`{target}` is outside `{root}`.", message_id="core.06j") from exc
    return rel.as_posix()


def resolve_state_dir(
    project_root: Path,
    state_dir: Path | None = None,
    *,
    local_mode: bool = False,
) -> Path:
    root = Path(project_root).resolve(strict=False)
    if state_dir is not None:
        resolved = Path(state_dir).resolve(strict=False)
        if local_mode and is_inside_worktree(root, resolved):
            raise UnsafePathError(
                f"sk8r: local mode keeps private state out of the project folder; `{resolved}` is inside `{root}`. Choose a state folder outside the project or inside `.git`.",
                message_id="core.09d",
            )
        return resolved

    dot_git = root / ".git"
    if dot_git.is_dir():
        return dot_git / "sk8r"
    if dot_git.is_file():
        try:
            text = dot_git.read_text(encoding="utf-8").strip()
        except OSError:
            text = ""
        if text.lower().startswith("gitdir:"):
            raw_gitdir = text.split(":", 1)[1].strip()
            gitdir_path = Path(raw_gitdir)
            if not gitdir_path.is_absolute():
                gitdir_path = (root / gitdir_path).resolve(strict=False)
            candidate = (gitdir_path / "sk8r").resolve(strict=False)
            if local_mode and is_inside_worktree(root, candidate):
                raise UnsafePathError(
                    f"sk8r: local mode keeps private state out of the project folder; `{candidate}` is inside `{root}`. Choose a state folder outside the project or inside `.git`.",
                    message_id="core.09d",
                )
            return candidate

    if local_mode:
        raise UnsafePathError(
            f"sk8r: local mode can't store private state inside `{root}` when there is no `.git` folder; pass an explicit `state_dir` outside the project.",
            message_id="core.09d",
        )
    return root / ".sk8r-state"
