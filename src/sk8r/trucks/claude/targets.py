"""
Written by: Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/trucks/claude.md
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from sk8r.core.errors import UnsafePathError
from sk8r.core.paths import assert_no_links_within, validate_relative_path
from sk8r.trucks.claude.config import MANAGED_FILES


@dataclass(frozen=True)
class WriteTarget:
    root: Path
    relative_path: str
    path: Path


def _plain_path(raw: str) -> Path:
    if os.name == "nt":
        raw = raw.replace("/", "\\")
        if raw[:8].upper() == "\\\\?\\UNC\\":
            raw = "\\\\" + raw[8:]
        elif raw.startswith("\\\\?\\"):
            raw = raw[4:]
        if raw.startswith(("\\\\?\\", "\\\\.\\")):
            raise UnsafePathError(f"The device path `{raw}` is not supported.")
    return Path(raw)


def _same_dir(left: Path, right: Path) -> bool:
    try:
        return os.path.samefile(left, right)
    except OSError:
        return False


def find_session_root(raw: str) -> Path | None:
    start = _plain_path(raw)
    if not start.is_absolute():
        return None
    start = start.resolve(strict=False)
    return next((path for path in (start, *start.parents) if os.path.lexists(path / ".git")), start)


def _governing_root(target: Path, session_root: Path | None) -> Path | None:
    for candidate in target.parents:
        if os.path.lexists(candidate / "sk8r.toml"):
            return candidate
        if session_root is not None and _same_dir(candidate, session_root):
            return candidate
    return None


def _check_links(target: Path, root: Path, session_root: Path | None) -> None:
    assert_no_links_within(root, target)
    for candidate in target.parents:
        if session_root is not None and _same_dir(candidate, session_root):
            assert_no_links_within(candidate, target)


def _absolute_target(raw: str) -> Path:
    if not raw.strip() or any(ord(char) < 32 for char in raw):
        raise UnsafePathError("The target path is empty or contains control characters.")
    target = _plain_path(raw)
    if not target.is_absolute():
        raise UnsafePathError(f"The target path `{raw}` is not absolute.")
    names = target.parts[1:]
    if ".." in names:
        raise UnsafePathError(f"The target path `{raw}` contains `..`.")
    if os.name == "nt" and any(":" in name or name.endswith((" ", ".")) for name in names):
        raise UnsafePathError(f"The target path `{raw}` is ambiguous on Windows.")
    return target


def resolve_write_target(raw: str, session_root: Path | None) -> WriteTarget | None:
    target = _absolute_target(raw)
    resolved = target.resolve(strict=False)
    root = _governing_root(target, session_root)
    if root is not None:
        _check_links(target, root, session_root)
    else:
        root = _governing_root(resolved, session_root)
    if session_root is not None and (root is None or not _same_dir(root, session_root)):
        for name in ("sk8r.toml", *MANAGED_FILES):
            if is_same_file(resolved, session_root, name):
                raise UnsafePathError(f"The target path `{raw}` is a link to this project's {name}.")
    if root is None:
        return None
    resolved_root = root.resolve(strict=False)
    try:
        relative = resolved.relative_to(resolved_root).as_posix()
    except ValueError as exc:
        raise UnsafePathError(f"The target path `{raw}` leaves the project.") from exc
    return WriteTarget(resolved_root, validate_relative_path(relative), resolved)


def is_same_file(path: Path, root: Path, relative_path: str) -> bool:
    try:
        return os.path.samefile(path, root.joinpath(*relative_path.split("/")))
    except FileNotFoundError:
        return False
