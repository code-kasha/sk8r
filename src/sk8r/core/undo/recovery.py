"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sk8r.core.errors import (
    NonRegularFileError,
    UndoError,
    UnsafePathError,
)
from sk8r.core.paths import assert_safe_private_path, ensure_private_dir
from sk8r.core.safewrite.snapshot import WriteReceipt, read_regular_bytes, sha256_bytes

RECOVERY_PREFIX = "recovery-"
RECOVERY_SUFFIX = ".json"
MARKER_TYPE = "unrecorded_mutation"
_ABOUT_THE_WRITE = frozenset({"type", "command", "created_at_ns", "reason"})
VALID_RECORD_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _backup_note(receipt: WriteReceipt) -> str:
    if receipt.kind in ("modified", "deleted") and receipt.backup_path is not None:
        return f"A verified backup of the prior content is at `{receipt.backup_path}`."
    if receipt.kind == "appended" and receipt.backup_path is not None:
        return f"An append-chunk backup is at `{receipt.backup_path}` (no full prior-file backup)."
    return f"No prior-content backup exists for `{receipt.kind}`."


def build_post_commit_undo_error(
    unfinished_dir: Path,
    receipt: WriteReceipt,
    *,
    command: str,
    primary_recorded: bool,
    exc: Exception | None,
) -> UndoError:
    has_full_backup = receipt.kind in ("modified", "deleted") and receipt.backup_path is not None
    base_details: dict[str, object] = {
        "committed": True,
        "record_id": receipt.record_id,
        "relative_path": receipt.relative_path,
        "kind": receipt.kind,
        "backup_path": str(receipt.backup_path) if receipt.backup_path is not None else None,
        "has_full_backup": has_full_backup,
    }
    if primary_recorded:
        return UndoError(
            f"sk8r: `{receipt.relative_path}` was updated and recorded in primary undo history, but updating backup history failed ({exc}).",
            message_id="core.20k",
            details={
                **base_details,
                "status": "incomplete_redundancy",
                "primary_recorded": True,
                "redundancy_recorded": False,
                "recovery_path": None,
                "recovery_written": False,
            },
        )
    recovery_path = write_recovery_marker(
        unfinished_dir,
        receipt,
        command=command,
        reason=str(exc),
    )
    conflict = None
    if recovery_path is not None:
        marker_note = f"Recovery marker saved at `{recovery_path}`."
    elif os.path.lexists(_marker_path(unfinished_dir, receipt.record_id)):
        conflict = _marker_path(unfinished_dir, receipt.record_id)
        marker_note = f"No recovery marker could be written: `{conflict}` is damaged or describes a different change, so sk8r left it alone."
    else:
        marker_note = "No recovery marker could be written."
    return UndoError(
        f"sk8r: `{receipt.relative_path}` was updated, but undo history could not be recorded ({exc}). {_backup_note(receipt)} {marker_note}",
        message_id="core.20k",
        details={
            **base_details,
            "status": "unrecorded",
            "primary_recorded": False,
            "redundancy_recorded": False,
            "recovery_path": str(recovery_path) if recovery_path is not None else None,
            "recovery_written": recovery_path is not None,
            "recovery_conflict": str(conflict) if conflict is not None else None,
        },
    )


@dataclass(frozen=True)
class RecoveryMarker:
    record_id: str
    relative_path: str
    kind: str
    committed: bool
    primary_recorded: bool
    before_sha256: str | None
    after_sha256: str | None
    backup_path: str | None
    has_full_backup: bool
    append_offset: int | None
    append_length: int | None
    append_sha256: str | None
    command: str
    created_at_ns: int
    reason: str
    marker_path: Path
    content_sha256: str


def _marker_path(unfinished_dir: Path, record_id: str) -> Path:
    return unfinished_dir / f"{RECOVERY_PREFIX}{record_id}{RECOVERY_SUFFIX}"


def write_recovery_marker(
    unfinished_dir: Path,
    receipt: WriteReceipt,
    *,
    command: str,
    reason: str,
) -> Path | None:
    state_dir = unfinished_dir.parent
    try:
        ensure_private_dir(state_dir, unfinished_dir)
        marker_path = assert_safe_private_path(
            state_dir,
            _marker_path(unfinished_dir, receipt.record_id),
            check_target=True,
        )
    except (OSError, NonRegularFileError, UnsafePathError):
        return None
    has_full_backup = receipt.kind in ("modified", "deleted") and receipt.backup_path is not None
    payload: dict[str, Any] = {
        "type": MARKER_TYPE, "record_id": receipt.record_id,
        "relative_path": receipt.relative_path, "kind": receipt.kind,
        "committed": True, "primary_recorded": False,
        "before_sha256": receipt.before_snapshot.sha256, "after_sha256": receipt.after_snapshot.sha256,
        "backup_path": str(receipt.backup_path) if receipt.backup_path is not None else None,
        "has_full_backup": has_full_backup, "append_offset": receipt.append_offset,
        "append_length": receipt.append_length, "append_sha256": receipt.append_sha256,
        "command": command, "created_at_ns": time.time_ns(), "reason": reason,
    }
    encoded = (json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")
    try:
        fd = os.open(marker_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        return marker_path
    except FileExistsError:
        existing = _load_marker(marker_path)
        if existing is None:
            return None
        same = all(getattr(existing, key) == value for key, value in payload.items() if key not in _ABOUT_THE_WRITE)
        return marker_path if same else None
    except OSError:
        return None


def clear_recovery_marker(unfinished_dir: Path, record_id: str) -> bool:
    state_dir = unfinished_dir.parent
    marker_path = _marker_path(unfinished_dir, record_id)
    try:
        assert_safe_private_path(state_dir, marker_path, check_target=True)
    except UnsafePathError:
        return False
    if not marker_path.exists():
        return False
    try:
        marker_path.unlink()
        return True
    except OSError:
        return False


def _load_marker(path: Path) -> RecoveryMarker | None:
    try:
        raw = read_regular_bytes(path)
        obj = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(obj, dict) or obj.get("type", MARKER_TYPE) != MARKER_TYPE:
        return None
    record_id, rel_path, kind = obj.get("record_id"), obj.get("relative_path"), obj.get("kind")
    if (
        not isinstance(record_id, str)
        or not VALID_RECORD_ID_RE.fullmatch(record_id)
        or record_id in (".", "..")
        or path.name != f"{RECOVERY_PREFIX}{record_id}{RECOVERY_SUFFIX}"
        or not isinstance(rel_path, str)
        or not rel_path
        or not isinstance(kind, str)
    ):
        return None

    def text(key: str) -> str | None:
        value = obj.get(key)
        return value if isinstance(value, str) else None

    def number(key: str) -> int | None:
        value = obj.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    return RecoveryMarker(
        record_id=record_id, relative_path=rel_path, kind=kind,
        committed=bool(obj.get("committed", True)), primary_recorded=bool(obj.get("primary_recorded", False)),
        before_sha256=text("before_sha256"), after_sha256=text("after_sha256"),
        backup_path=text("backup_path"), has_full_backup=bool(obj.get("has_full_backup", False)),
        append_offset=number("append_offset"), append_length=number("append_length"),
        append_sha256=text("append_sha256"), command=str(obj.get("command", "sk8r")),
        created_at_ns=number("created_at_ns") or 0, reason=str(obj.get("reason", "")),
        marker_path=path, content_sha256=sha256_bytes(raw),
    )


def load_recovery_markers(
    unfinished_dir: Path,
    *,
    recorded_ids: set[str] | None = None,
) -> tuple[tuple[RecoveryMarker, ...], tuple[Path, ...]]:
    state_dir = unfinished_dir.parent
    assert_safe_private_path(state_dir, unfinished_dir, check_target=True)
    if not unfinished_dir.is_dir():
        return (), ()
    try:
        entries = sorted(unfinished_dir.iterdir())
    except OSError as exc:
        raise UndoError(
            f"sk8r: can't inspect `{unfinished_dir}` for recovery markers: {exc}.",
            message_id="core.20k",
        ) from exc
    markers: list[RecoveryMarker] = []
    corrupt: list[Path] = []
    for path in entries:
        if not (path.name.startswith(RECOVERY_PREFIX) and path.name.endswith(RECOVERY_SUFFIX)):
            continue
        assert_safe_private_path(state_dir, path, check_target=True)
        marker = _load_marker(path)
        if marker is None:
            corrupt.append(path)
        elif marker.record_id not in (recorded_ids or set()):
            markers.append(marker)
    return tuple(markers), tuple(corrupt)
