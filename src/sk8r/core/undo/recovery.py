"""
Written by: Gemini 4 Neon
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
    ConfirmationRequiredError,
    NonRegularFileError,
    UndoError,
    UnsafePathError,
)
from sk8r.core.paths import assert_safe_private_path, ensure_private_dir
from sk8r.core.safewrite.snapshot import WriteReceipt

RECOVERY_PREFIX = "recovery-"
RECOVERY_SUFFIX = ".json"
_VALID_RECORD_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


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
    marker_note = (
        f"Recovery marker saved at `{recovery_path}`."
        if recovery_path is not None
        else "No recovery marker could be written."
    )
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
            unfinished_dir / f"{RECOVERY_PREFIX}{receipt.record_id}{RECOVERY_SUFFIX}",
            check_target=True,
        )
    except (OSError, NonRegularFileError, UnsafePathError):
        return None
    has_full_backup = receipt.kind in ("modified", "deleted") and receipt.backup_path is not None
    payload: dict[str, Any] = {
        "type": "unrecorded_mutation", "record_id": receipt.record_id,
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
    except OSError:
        return None


def clear_recovery_marker(unfinished_dir: Path, record_id: str) -> bool:
    state_dir = unfinished_dir.parent
    marker_path = unfinished_dir / f"{RECOVERY_PREFIX}{record_id}{RECOVERY_SUFFIX}"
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


def load_recovery_markers(
    unfinished_dir: Path,
    *,
    recorded_ids: set[str] | None = None,
) -> tuple[tuple[RecoveryMarker, ...], tuple[Path, ...]]:
    state_dir = unfinished_dir.parent
    assert_safe_private_path(state_dir, unfinished_dir, check_target=True)
    if not unfinished_dir.is_dir():
        return (), ()
    markers: list[RecoveryMarker] = []
    corrupt: list[Path] = []
    known = recorded_ids or set()
    try:
        entries = sorted(unfinished_dir.iterdir())
    except OSError as exc:
        raise UndoError(
            f"sk8r: can't inspect `{unfinished_dir}` for recovery markers: {exc}.",
            message_id="core.20k",
        ) from exc
    for path in entries:
        if not (path.name.startswith(RECOVERY_PREFIX) and path.name.endswith(RECOVERY_SUFFIX)):
            continue
        assert_safe_private_path(state_dir, path, check_target=True)
        try:
            obj = json.loads(path.read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            corrupt.append(path)
            continue
        if not isinstance(obj, dict):
            corrupt.append(path)
            continue
        record_id = obj.get("record_id")
        rel_path = obj.get("relative_path")
        kind = obj.get("kind")
        if (
            not isinstance(record_id, str)
            or not _VALID_RECORD_ID_RE.fullmatch(record_id)
            or record_id in (".", "..")
            or path.name != f"{RECOVERY_PREFIX}{record_id}{RECOVERY_SUFFIX}"
            or not isinstance(rel_path, str)
            or not rel_path
            or not isinstance(kind, str)
        ):
            corrupt.append(path)
            continue
        if record_id in known:
            continue
        raw_off, raw_len = obj.get("append_offset"), obj.get("append_length")
        raw_ts = obj.get("created_at_ns")
        markers.append(
            RecoveryMarker(
                record_id=record_id, relative_path=rel_path, kind=kind,
                committed=bool(obj.get("committed", True)),
                primary_recorded=bool(obj.get("primary_recorded", False)),
                before_sha256=obj.get("before_sha256") if isinstance(obj.get("before_sha256"), str) else None,
                after_sha256=obj.get("after_sha256") if isinstance(obj.get("after_sha256"), str) else None,
                backup_path=obj.get("backup_path") if isinstance(obj.get("backup_path"), str) else None,
                has_full_backup=bool(obj.get("has_full_backup", False)),
                append_offset=raw_off if isinstance(raw_off, int) and not isinstance(raw_off, bool) else None,
                append_length=raw_len if isinstance(raw_len, int) and not isinstance(raw_len, bool) else None,
                append_sha256=obj.get("append_sha256") if isinstance(obj.get("append_sha256"), str) else None,
                command=str(obj.get("command", "sk8r")),
                created_at_ns=raw_ts if isinstance(raw_ts, int) and not isinstance(raw_ts, bool) else 0,
                reason=str(obj.get("reason", "")), marker_path=path,
            )
        )
    return tuple(markers), tuple(corrupt)


def validate_record_id(record_id: str) -> str:
    if not record_id or record_id in (".", "..") or not _VALID_RECORD_ID_RE.fullmatch(record_id):
        raise UndoError(
            f"sk8r: invalid recovery record ID `{record_id}`.",
            message_id="core.20k",
        )
    return record_id


def resolve_recovery_markers(
    unfinished_dir: Path,
    *,
    record_ids: tuple[str, ...] | None = None,
    resolve_all: bool = False,
    confirmed: bool = False,
    dry_run: bool = False,
    recorded_ids: set[str] | None = None,
) -> tuple[tuple[RecoveryMarker, ...], tuple[Path, ...], tuple[str, ...]]:
    markers, corrupt = load_recovery_markers(unfinished_dir, recorded_ids=recorded_ids)
    by_id = {m.record_id: m for m in markers}
    if record_ids:
        selected: list[RecoveryMarker] = []
        seen: set[str] = set()
        for raw_id in record_ids:
            rid = validate_record_id(raw_id)
            if rid in seen:
                continue
            seen.add(rid)
            if rid not in by_id:
                raise UndoError(
                    f"sk8r: no unresolved recovery marker found for `{rid}`.",
                    message_id="core.20k",
                )
            selected.append(by_id[rid])
        targets = tuple(selected)
    elif resolve_all or not confirmed or dry_run:
        targets = markers
    else:
        raise UndoError(
            "sk8r: specify `--id <record_id>` or `--all` to resolve recovery markers.",
            message_id="core.20k",
        )

    if not targets or dry_run:
        return targets, corrupt, ()
    if not confirmed:
        raise ConfirmationRequiredError(
            "sk8r: nothing changed. Inspect the unresolved recovery markers first, then confirm with `--yes` and `--id` or `--all`.",
            message_id="core.08b",
        )
    state_dir = unfinished_dir.parent
    cleared_ids: list[str] = []
    for marker in targets:
        try:
            assert_safe_private_path(state_dir, marker.marker_path, check_target=True)
            marker.marker_path.unlink()
            cleared_ids.append(marker.record_id)
        except (OSError, UnsafePathError):
            pass
    return targets, corrupt, tuple(cleared_ids)
