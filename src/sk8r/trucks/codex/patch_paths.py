"""
Written by: GPT-6.2 Sol, Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from sk8r.core.errors import UnsafePathError
from sk8r.core.paths import assert_no_links_within, validate_relative_path

_BEGIN = "*** Begin Patch"
_END = "*** End Patch"
_MOVE = "*** Move to: "
_OPERATIONS = {"*** Add File: ": "add", "*** Delete File: ": "delete", "*** Update File: ": "update"}


def _patch_paths(command: str) -> tuple[str, ...]:
    lines = command.strip(" \t\r\n").replace("\r\n", "\n").split("\n")
    if len(lines) < 3 or lines[0] != _BEGIN or lines[-1] != _END:
        raise UnsafePathError("Expected a plain apply_patch document with begin and end markers.")

    paths: list[str] = []
    operation = ""
    can_move = False
    for line in lines[1:-1]:
        if operation == "update" and line.startswith(" "):
            can_move = False
            continue
        header = line.strip()
        for prefix, next_operation in _OPERATIONS.items():
            if header.startswith(prefix):
                paths.append(header[len(prefix):])
                operation = next_operation
                can_move = operation == "update"
                break
        else:
            if can_move and line.rstrip().startswith(_MOVE):
                paths.append(line.rstrip()[len(_MOVE):])
            elif header.startswith("***"):
                if operation != "update" or line.rstrip() != "*** End of File":
                    raise UnsafePathError("Unrecognized or ambiguous apply_patch directive.")
            elif operation == "add" and line.startswith("+"):
                pass
            elif operation != "update" or not (
                not line or line.startswith(("+", "-", "@@"))
            ):
                raise UnsafePathError("Unrecognized apply_patch hunk.")
            can_move = False

    if not paths:
        raise UnsafePathError("No file targets in apply_patch input.")
    return tuple(dict.fromkeys(paths))


def _windows_reserved(part: str) -> bool:
    is_reserved = getattr(os.path, "isreserved", None)
    if is_reserved is not None:
        return is_reserved(part)
    return (
        part.endswith((" ", "."))
        or any(char in '<>"|?*' for char in part)
        or Path(part).is_reserved()
    )


def _same_dir(left: Path, right: Path) -> bool:
    try:
        return os.path.samefile(left, right)
    except OSError:
        return False


def _project_target(raw: str, *, cwd: Path, root: Path) -> Path:
    raw_path = Path(raw)
    if raw_path.anchor and not raw_path.is_absolute():
        raise UnsafePathError("Drive-relative or rooted patch path has no absolute base.")
    parts = raw_path.parts
    if raw_path.is_absolute():
        if ".." in parts:
            raise UnsafePathError(f"The absolute patch path `{raw}` contains `..`.")
        base = next((parent for parent in reversed(raw_path.parents) if _same_dir(parent, root)), None)
        if base is None:
            raise UnsafePathError(f"The patch path `{raw}` leaves the project.")
        return root / raw_path.relative_to(base)
    folder = cwd.resolve(strict=True)
    while parts and parts[0] == "..":
        cwd, folder, parts = cwd.parent, folder.parent, parts[1:]
        if not _same_dir(cwd, folder):
            raise UnsafePathError(f"The patch path `{raw}` uses `..` from a linked folder.")
    target = folder.joinpath(*parts)
    if not target.is_relative_to(root):
        raise UnsafePathError(f"The patch path `{raw}` leaves the project.")
    return target


def verified_patch_paths(command: str, *, cwd: Path, root: Path) -> tuple[str, ...]:
    paths: dict[str, None] = {}
    for raw in _patch_paths(command):
        if raw != raw.strip() or any(ord(char) < 32 for char in raw):
            raise UnsafePathError("Ambiguous whitespace or control characters in a patch path.")
        if raw.startswith("~") or (os.name != "nt" and "\\" in raw):
            raise UnsafePathError("Unsupported home-relative or backslash path in a patch.")
        target = _project_target(raw, cwd=cwd, root=root)
        relative = target.relative_to(root)
        validate_relative_path(relative.as_posix())
        if os.name == "nt" and any(":" in part for part in relative.parts):
            raise UnsafePathError("Unsupported colon in a patch path.")
        if os.name == "nt" and any(_windows_reserved(part) for part in relative.parts):
            raise UnsafePathError("Reserved or ambiguous Windows patch path.")
        assert_no_links_within(root, target, check_target=True)
        try:
            info = target.lstat()
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
                raise UnsafePathError("Patch targets must be regular files without hard links.")
        verified = target.resolve(strict=False).relative_to(root).as_posix()
        paths[validate_relative_path(verified)] = None
    return tuple(paths)
