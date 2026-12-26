"""
Written by: Claude Opus 5.6, Gemini 4 Neon, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode)
Reviewed by: Gemini Helium (High), Grok 4.5
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from sk8r.core.errors import UnsafePathError
from sk8r.core.paths import assert_no_links_within, inspect_link_state, validate_relative_path
from sk8r.trucks.shared.protected_files import GUARD_FILES, is_same_file

_DRIVE_PATH_RE = re.compile(r"\\\\\?\\[A-Za-z]:\\")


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
        elif _DRIVE_PATH_RE.match(raw):
            raw = raw[4:]
        if raw.startswith(("\\\\?\\", "\\\\.\\", "\\??\\")):
            raise UnsafePathError(f"The device path `{raw}` is not supported.")
    return Path(raw)


def _same_dir(left: Path, right: Path) -> bool:
    try:
        return os.path.samefile(left, right)
    except OSError:
        return False


def _windows_reserved(part: str) -> bool:
    is_reserved = getattr(os.path, "isreserved", None)
    if is_reserved is not None:
        return is_reserved(part)
    return (
        part.endswith((" ", "."))
        or any(char in '<>"|?*' for char in part)
        or Path(part).is_reserved()
    )


def find_session_root(raw: str) -> Path | None:
    if not raw.strip():
        return None
    start = _plain_path(raw)
    if not start.is_absolute():
        return None
    start = start.resolve(strict=False)
    return next((path for path in (start, *start.parents) if os.path.lexists(path / ".git")), start)


def _check_windows_names(path: Path, raw: str) -> None:
    if os.name == "nt" and any(":" in name or _windows_reserved(name) for name in path.parts[1:]):
        raise UnsafePathError(f"The target path `{raw}` is ambiguous on Windows.")


def _absolute_target(raw: str, cwd: Path | None) -> Path:
    if not raw.strip() or any(ord(char) < 32 for char in raw):
        raise UnsafePathError("The target path is empty or contains control characters.")
    if raw.startswith("~"):
        raise UnsafePathError(f"The home-relative target path `{raw}` is not supported.")
    target = _plain_path(raw)
    if target.anchor and not target.is_absolute():
        raise UnsafePathError(f"The target path `{raw}` has no absolute base.")
    parts = target.parts
    if target.is_absolute():
        folder, parts = Path(target.anchor), parts[1:]
    else:
        if cwd is None or not cwd.is_absolute():
            raise UnsafePathError(f"The target path `{raw}` is not absolute and has no working directory.")
        folder = cwd.resolve(strict=False)
        while parts and parts[0] == "..":
            cwd, folder, parts = cwd.parent, folder.parent, parts[1:]
            if not _same_dir(cwd, folder):
                raise UnsafePathError(f"The target path `{raw}` uses `..` from a linked folder.")
    if ".." in parts:
        raise UnsafePathError(f"The target path `{raw}` contains `..`.")
    combined = folder.joinpath(*parts)
    _check_windows_names(combined, raw)
    return combined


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


def _check_session_files(resolved: Path, session_root: Path, raw: str, own_files: tuple[str, ...]) -> None:
    for name in ("sk8r.toml", *GUARD_FILES, *own_files):
        if is_same_file(resolved, session_root, name):
            raise UnsafePathError(f"The target path `{raw}` is a link to this project's {name}.")


def _is_inside(path: Path, folder: Path | None) -> bool:
    return folder is not None and path.is_relative_to(folder.resolve(strict=False))


def assert_single_regular_file(path: Path) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
        raise UnsafePathError(f"{path.name} must be a regular file without hard links.")


def resolve_write_target(
    raw: str,
    session_root: Path | None,
    cwd: Path | None = None,
    *,
    stay_inside: bool = False,
    own_files: tuple[str, ...] = (),
) -> WriteTarget | None:
    target = _absolute_target(raw, cwd)
    resolved = target.resolve(strict=False)
    root = _governing_root(target, session_root)
    if root is not None:
        _check_links(target, root, session_root)
    else:
        root = _governing_root(resolved, session_root)
    if stay_inside and not _is_inside(resolved, session_root):
        raise UnsafePathError(f"The target path `{raw}` leaves the project.")
    if session_root is not None and (root is None or not _same_dir(root, session_root)):
        _check_session_files(resolved, session_root, raw, own_files)
    if root is None:
        assert_single_regular_file(resolved)
        return None
    if inspect_link_state(root / ".git"):
        raise UnsafePathError("The Git marker is a link or reparse point.")
    resolved_root = root.resolve(strict=False)
    if not resolved.is_relative_to(resolved_root):
        raise UnsafePathError(f"The target path `{raw}` leaves the project.")
    relative = resolved.relative_to(resolved_root).as_posix()
    return WriteTarget(resolved_root, validate_relative_path(relative), resolved)
