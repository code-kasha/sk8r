"""
Written by: Claude Opus 5.6
Reviewed by:
Date: 2026-12-23
Docs: src/sk8r/docs/code/trucks/claude.md
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from sk8r.core.errors import UnsafePathError
from sk8r.core.paths import assert_no_links_within, validate_relative_path


@dataclass(frozen=True)
class WriteTarget:
    root: Path
    relative_path: str
    path: Path


def _governing_root(target: Path, session_dir: Path | None) -> Path | None:
    fallback: Path | None = None
    for candidate in target.parents:
        if os.path.lexists(candidate / "sk8r.toml"):
            return candidate
        if session_dir is not None and candidate.resolve(strict=False) == session_dir:
            if os.path.lexists(candidate / ".git"):
                return candidate
            fallback = candidate
    return fallback


def _absolute_target(raw: str) -> Path:
    if not raw.strip() or any(ord(char) < 32 for char in raw):
        raise UnsafePathError("The target path is empty or contains control characters.")
    target = Path(raw)
    if not target.is_absolute():
        raise UnsafePathError(f"The target path `{raw}` is not absolute.")
    names = target.parts[1:]
    if ".." in names:
        raise UnsafePathError(f"The target path `{raw}` contains `..`.")
    if os.name == "nt" and any(":" in name or name.endswith((" ", ".")) for name in names):
        raise UnsafePathError(f"The target path `{raw}` is ambiguous on Windows.")
    return target


def resolve_write_target(raw: str, session_dir: Path | None) -> WriteTarget | None:
    target = _absolute_target(raw)
    session_root = session_dir.resolve(strict=False) if session_dir is not None else None
    resolved = target.resolve(strict=False)
    root = _governing_root(target, session_root)
    if root is not None:
        assert_no_links_within(root, target)
    else:
        root = _governing_root(resolved, session_root)
        if root is None:
            return None
    resolved_root = root.resolve(strict=False)
    try:
        relative = resolved.relative_to(resolved_root).as_posix()
    except ValueError as exc:
        raise UnsafePathError(f"The target path `{raw}` leaves the project.") from exc
    return WriteTarget(resolved_root, validate_relative_path(relative), resolved)


def is_same_file(target: WriteTarget, relative_path: str) -> bool:
    try:
        return os.path.samefile(target.path, target.root.joinpath(*relative_path.split("/")))
    except FileNotFoundError:
        return False
