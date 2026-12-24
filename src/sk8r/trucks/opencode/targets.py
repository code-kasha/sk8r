"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon
Reviewed by: Gemini Helium (Medium), GPT-6.3 Astra, Claude Opus 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from sk8r.core.errors import UnsafePathError
from sk8r.core.paths import assert_no_links_within, inspect_link_state, validate_relative_path
from sk8r.trucks.opencode.config import PROTECTED_FILES

_BEGIN = "*** Begin Patch"
_END = "*** End Patch"
_MOVE = "*** Move to: "
_OPERATIONS = {"*** Add File: ": "add", "*** Delete File: ": "delete", "*** Update File: ": "update"}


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
    if not isinstance(raw, str) or not raw.strip():
        return None
    start = _plain_path(raw)
    if not start.is_absolute():
        return None
    start = start.resolve(strict=False)
    for candidate in (start, *start.parents):
        marker = candidate / ".git"
        if inspect_link_state(marker):
            raise UnsafePathError("The Git marker is a link or reparse point.")
        if os.path.lexists(marker):
            return candidate
    return start


def _validate_patch_target(target: str) -> str:
    if (
        not target
        or target != target.strip()
        or target.startswith("\ufeff")
        or target.endswith("\ufeff")
        or "\r" in target
    ):
        raise UnsafePathError("Ambiguous whitespace, CR, or BOM in patch target.")
    return target


def extract_patch_paths(patch_text: str) -> tuple[str, ...]:
    if not isinstance(patch_text, str):
        raise UnsafePathError("Expected patch text as a string.")
    lines = patch_text.strip(" \t\r\n").replace("\r\n", "\n").split("\n")
    if len(lines) < 3 or lines[0] != _BEGIN or lines[-1] != _END:
        raise UnsafePathError("Expected a plain patch with begin and end markers.")

    paths: list[str] = []
    operation = ""
    can_move = False
    for line in lines[1:-1]:
        if operation == "update" and line.startswith(" "):
            can_move = False
            continue
        left = line.lstrip()
        header = left.rstrip()
        for prefix, next_operation in _OPERATIONS.items():
            if left.startswith(prefix):
                target = _validate_patch_target(left[len(prefix) :])
                paths.append(target)
                operation = next_operation
                can_move = operation == "update"
                break
        else:
            if can_move and line.startswith(_MOVE):
                target = _validate_patch_target(line[len(_MOVE) :])
                paths.append(target)
            elif header.startswith("***"):
                if operation != "update" or line.rstrip() != "*** End of File":
                    raise UnsafePathError("Unrecognized or ambiguous patch directive.")
            elif operation == "add" and line.startswith("+"):
                pass
            elif operation != "update" or not (not line or line.startswith(("+", "-", "@@"))):
                raise UnsafePathError("Unrecognized patch hunk.")
            can_move = False

    if not paths:
        raise UnsafePathError("No file targets in patch input.")
    return tuple(dict.fromkeys(paths))


def _governing_root(target: Path, session_root: Path | None) -> Path | None:
    for candidate in target.parents:
        if os.path.lexists(candidate / "sk8r.toml"):
            return candidate
        if session_root is not None and _same_dir(candidate, session_root):
            return candidate
    return None


def _check_links(target: Path, root: Path, session_root: Path | None) -> None:
    assert_no_links_within(root, target, check_target=True)
    for candidate in target.parents:
        if session_root is not None and _same_dir(candidate, session_root):
            assert_no_links_within(candidate, target, check_target=True)


def _checked_parts(path: Path, raw: str) -> None:
    names = path.parts[1:] if path.is_absolute() else path.parts
    if os.name == "nt" and any(":" in name or _windows_reserved(name) for name in names):
        raise UnsafePathError(f"The target path `{raw}` is ambiguous on Windows.")


def _normalize_target(raw: str, cwd: Path | None) -> Path:
    if not raw.strip() or any(ord(char) < 32 for char in raw):
        raise UnsafePathError("The target path is empty or contains control characters.")
    if raw.startswith("~"):
        raise UnsafePathError(f"The home-relative target path `{raw}` is not supported.")
    target = _plain_path(raw)
    if target.anchor and not target.is_absolute():
        raise UnsafePathError(f"The target path `{raw}` has no absolute base.")
    if target.is_absolute():
        if ".." in target.parts[1:]:
            raise UnsafePathError(f"The target path `{raw}` contains `..`.")
        _checked_parts(target, raw)
        return target
    if cwd is None or not cwd.is_absolute():
        raise UnsafePathError(f"The relative target path `{raw}` has no working directory.")
    parts = target.parts
    folder = cwd.resolve(strict=False)
    current = cwd
    while parts and parts[0] == "..":
        current, folder, parts = current.parent, folder.parent, parts[1:]
        if not _same_dir(current, folder):
            raise UnsafePathError(f"The target path `{raw}` uses `..` from a linked folder.")
    if ".." in parts:
        raise UnsafePathError(f"The target path `{raw}` contains `..`.")
    combined = folder.joinpath(*parts)
    _checked_parts(combined, raw)
    return combined


def _assert_regular_single_link(path: Path, raw: str) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
        raise UnsafePathError(
            f"The target path `{raw}` must be a regular file without hard links."
        )


def resolve_write_target(
    raw: str, session_root: Path | None, cwd: Path | None = None
) -> WriteTarget | None:
    target = _normalize_target(raw, cwd)
    resolved = target.resolve(strict=False)
    root = _governing_root(target, session_root)
    if root is not None:
        _check_links(target, root, session_root)
    else:
        root = _governing_root(resolved, session_root)
    if session_root is not None and (root is None or not _same_dir(root, session_root)):
        for name in ("sk8r.toml", *PROTECTED_FILES):
            if is_same_file(resolved, session_root, name):
                raise UnsafePathError(f"The target path `{raw}` is a link to this project's {name}.")
    _assert_regular_single_link(target, raw)
    if resolved != target:
        _assert_regular_single_link(resolved, raw)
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
    except OSError:
        return False
