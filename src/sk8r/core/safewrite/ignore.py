"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import os
from pathlib import Path

from sk8r.core.errors import Sk8rError
from sk8r.core.paths import is_link_or_reparse
from sk8r.core.safewrite.file_ops import ensure_parents_safe
from sk8r.core.safewrite.os_lock import publish_lockfile
from sk8r.core.safewrite.snapshot import read_regular_bytes

IGNORE_NAME = ".gitignore"
STATE_DIR_NAME = ".sk8r-state"
STATE_IGNORE_CONTENT = b"# Written by sk8r: this folder holds private state, so Git leaves it alone.\n*\n"
_STATE_ENTRIES = frozenset({"backups", "locks", "pulse_notices.json", "undo", "unfinished"})


def state_needs_ignore(project_root: Path, state_dir: Path) -> bool:
    if state_dir == project_root or state_dir in project_root.parents:
        return False
    if any(part.lower() == ".git" for part in state_dir.parts):
        return False
    if os.path.lexists(state_dir / IGNORE_NAME):
        return False
    if state_dir.name.lower() == STATE_DIR_NAME:
        return True
    try:
        names = {entry.name for entry in state_dir.iterdir()}
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return not names or ("locks" in names and names <= _STATE_ENTRIES)


def add_ignore_file(folder: Path, content: bytes) -> None:
    target = folder / IGNORE_NAME
    if os.path.lexists(target):
        return
    try:
        publish_lockfile(target, content)
    except OSError as exc:
        raise Sk8rError(
            f"sk8r: can't write `{target}`, which keeps private files out of Git: {exc}; nothing else was written.",
            message_id="core.09d",
        ) from exc


def remove_ignore_file(folder: Path, content: bytes) -> None:
    target = folder / IGNORE_NAME
    if is_link_or_reparse(target) or not target.is_file():
        return
    try:
        if read_regular_bytes(target, len(content) + 1) == content:
            target.unlink()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise Sk8rError(
            f"sk8r: can't remove `{target}`, so Git would still ignore these files: {exc}; nothing else was written.",
            message_id="core.09d",
        ) from exc


def sync_folder_ignore(base: Path, folder: Path, content: bytes, *, share: bool) -> None:
    if share:
        remove_ignore_file(folder, content)
        return
    ensure_parents_safe(base, folder)
    add_ignore_file(folder, content)
