"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), Claude Opus 5.6
Date: 2026-12-27
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import stat
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

from sk8r.core.errors import NonRegularFileError, UndoError, UnsafePathError
from sk8r.core.paths import assert_safe_private_path, ensure_private_dir
from sk8r.core.safewrite.snapshot import read_regular_bytes
from sk8r.core.undo.combine import combine_in_order, path_key
from sk8r.core.undo.models import VALID_UNDO_KINDS, DamagedRecord, UndoRecord
from sk8r.core.undo.recovery import RECOVERY_PREFIX, RECOVERY_SUFFIX
from sk8r.core.undo.verify import validate_committed_integrity


def history_digest(
    history_file: Path,
    last_good_file: Path,
    *,
    unfinished_dir: Path | None = None,
) -> str:
    state_dir = history_file.parent.parent
    hasher = hashlib.sha256()
    for path in (history_file, last_good_file):
        assert_safe_private_path(state_dir, path, check_target=True)
        if path.exists():
            try:
                data = read_regular_bytes(path)
            except OSError:
                hasher.update(b"err:")
                continue
            hasher.update(b"1:")
            hasher.update(str(len(data)).encode("ascii"))
            hasher.update(b":")
            hasher.update(data)
        else:
            hasher.update(b"0:")
    if unfinished_dir is not None:
        assert_safe_private_path(state_dir, unfinished_dir, check_target=True)
        if unfinished_dir.is_dir():
            try:
                entries = sorted(unfinished_dir.iterdir())
            except OSError as exc:
                raise UndoError(
                    f"sk8r: can't inspect `{unfinished_dir}` for recovery markers: {exc}.",
                    message_id="core.20k",
                ) from exc
            for marker in entries:
                if not (marker.name.startswith(RECOVERY_PREFIX) and marker.name.endswith(RECOVERY_SUFFIX)):
                    continue
                assert_safe_private_path(state_dir, marker, check_target=True)
                hasher.update(b"m:")
                hasher.update(marker.name.encode("utf-8"))
                hasher.update(b":")
                try:
                    hasher.update(read_regular_bytes(marker))
                except OSError:
                    hasher.update(b"err:")
    return hasher.hexdigest()


def parse_history_line(idx: int, raw_line: bytes) -> UndoRecord | str | DamagedRecord:
    preview = raw_line[:80].decode("utf-8", errors="replace")
    try:
        obj = json.loads(raw_line.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        return DamagedRecord(line_number=idx, reason=f"unreadable JSON ({exc})", raw_preview=preview)
    if not isinstance(obj, dict):
        return DamagedRecord(line_number=idx, reason="entry isn't a JSON object", raw_preview=preview)

    entry_type = obj.get("type")
    if entry_type == "reversed":
        target_id = obj.get("reverses")
        if isinstance(target_id, str) and target_id:
            return target_id
        return DamagedRecord(line_number=idx, reason="missing reversed record ID", raw_preview=preview)
    if entry_type != "change":
        return DamagedRecord(line_number=idx, reason=f"unknown entry type `{entry_type}`", raw_preview=preview)

    record_id, rel_path, kind, committed, seq = (
        obj.get("record_id"),
        obj.get("relative_path"),
        obj.get("kind"),
        obj.get("committed"),
        obj.get("sequence_ns"),
    )
    hint_path = rel_path if isinstance(rel_path, str) and rel_path else None
    if (
        not isinstance(record_id, str)
        or not record_id
        or not isinstance(rel_path, str)
        or not rel_path
        or not isinstance(kind, str)
        or kind not in VALID_UNDO_KINDS
        or not isinstance(committed, bool)
        or isinstance(seq, bool)
        or not isinstance(seq, int)
    ):
        return DamagedRecord(
            line_number=idx,
            reason="missing or invalid record fields",
            raw_preview=preview,
            relative_path=hint_path,
        )

    raw_off, raw_len = obj.get("append_offset"), obj.get("append_length")
    rec = UndoRecord(
        record_id=record_id,
        sequence_ns=seq,
        relative_path=rel_path,
        kind=kind,
        before_sha256=obj.get("before_sha256") if isinstance(obj.get("before_sha256"), str) else None,
        after_sha256=obj.get("after_sha256") if isinstance(obj.get("after_sha256"), str) else None,
        backup_name=obj.get("backup_name") if isinstance(obj.get("backup_name"), str) else None,
        command=str(obj.get("command", "sk8r")),
        committed=committed,
        append_offset=raw_off if isinstance(raw_off, int) and not isinstance(raw_off, bool) else None,
        append_length=raw_len if isinstance(raw_len, int) and not isinstance(raw_len, bool) else None,
        append_sha256=obj.get("append_sha256") if isinstance(obj.get("append_sha256"), str) else None,
    )
    err = validate_committed_integrity(rec)
    if err is not None:
        return DamagedRecord(line_number=idx, reason=err, raw_preview=preview, relative_path=rel_path)
    return rec


def preflight_history_writable(
    undo_dir: Path,
    history_file: Path,
    last_good_file: Path,
) -> None:
    state_dir = undo_dir.parent
    try:
        ensure_private_dir(state_dir, undo_dir)
    except (OSError, NonRegularFileError) as exc:
        raise UndoError(
            f"sk8r: can't prepare undo folder `{undo_dir}`: {exc}; nothing was written.",
            message_id="core.20k",
            details={"committed": False, "stage": "preflight", "primary_recorded": False, "redundancy_recorded": False},
        ) from exc
    for target_file in (history_file, last_good_file):
        assert_safe_private_path(state_dir, target_file, check_target=True)
        if target_file.exists():
            try:
                with target_file.open("r+b"):
                    pass
            except OSError as exc:
                raise UndoError(
                    f"sk8r: undo history `{target_file}` isn't readable and writable ({exc}); nothing was written.",
                    message_id="core.20k",
                    details={"committed": False, "stage": "preflight", "primary_recorded": False, "redundancy_recorded": False},
                ) from exc
    probe_path = assert_safe_private_path(state_dir, undo_dir / f".preflight-{uuid.uuid4().hex}.tmp", check_target=True)
    try:
        fd = os.open(probe_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        probe_path.unlink(missing_ok=True)
    except OSError as exc:
        try:
            probe_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise UndoError(
            f"sk8r: undo folder `{undo_dir}` isn't writable ({exc}); nothing was written.",
            message_id="core.20k",
            details={"committed": False, "stage": "preflight", "primary_recorded": False, "redundancy_recorded": False},
        ) from exc


def _append_single_jsonl(state_dir: Path, target_file: Path, line: bytes) -> None:
    assert_safe_private_path(state_dir, target_file, check_target=True)
    flags = os.O_RDWR | os.O_CREAT | os.O_APPEND
    for name in ("O_BINARY", "O_NOFOLLOW", "O_NONBLOCK"):
        flags |= getattr(os, name, 0)
    fd = os.open(target_file, flags, 0o666)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "not a regular file", str(target_file))
        with os.fdopen(fd, "r+b", closefd=False) as handle:
            needs_nl = False
            if handle.seek(0, os.SEEK_END) > 0:
                handle.seek(-1, os.SEEK_END)
                needs_nl = handle.read(1) != b"\n"
            handle.seek(0, os.SEEK_END)
            handle.write((b"\n" + line) if needs_nl else line)
            handle.flush()
            os.fsync(fd)
    finally:
        os.close(fd)


def append_history_files(
    undo_dir: Path,
    history_file: Path,
    last_good_file: Path,
    payload: dict[str, Any],
) -> tuple[bool, bool, Exception | None]:
    state_dir = undo_dir.parent
    line = (json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n").encode()
    try:
        ensure_private_dir(state_dir, undo_dir)
        _append_single_jsonl(state_dir, history_file, line)
    except (OSError, NonRegularFileError, UnsafePathError) as exc:
        return False, False, exc
    try:
        _append_single_jsonl(state_dir, last_good_file, line)
    except (OSError, NonRegularFileError, UnsafePathError) as exc:
        return True, False, exc
    return True, True, None


def append_history_jsonl(
    undo_dir: Path,
    history_file: Path,
    last_good_file: Path,
    payload: dict[str, Any],
) -> None:
    primary_ok, redundancy_ok, exc = append_history_files(undo_dir, history_file, last_good_file, payload)
    if not primary_ok or not redundancy_ok:
        raise UndoError(
            "sk8r: can't write the undo history in the project's `.git` folder. Let your chat write in the project, `.git` included, or run the command in a terminal.",
            message_id="core.20k",
            details={"primary_recorded": primary_ok, "redundancy_recorded": redundancy_ok},
        ) from exc


def load_recorded_change_ids(history_file: Path) -> set[str]:
    records, _, _ = load_entries_from(history_file)
    return {rec.record_id for rec in records if rec.committed}


def load_entries_from(path: Path) -> tuple[list[UndoRecord], set[str], list[DamagedRecord]]:
    state_dir = path.parent.parent
    assert_safe_private_path(state_dir, path, check_target=True)
    records: list[UndoRecord] = []
    reversed_ids: set[str] = set()
    damaged: list[DamagedRecord] = []
    if not path.exists():
        return records, reversed_ids, damaged
    try:
        raw_lines = read_regular_bytes(path).splitlines()
    except OSError as exc:
        return records, reversed_ids, [DamagedRecord(line_number=0, reason=str(exc), raw_preview="")]

    for idx, raw_line in enumerate(raw_lines, start=1):
        if not raw_line.strip():
            continue
        parsed = parse_history_line(idx, raw_line)
        if isinstance(parsed, str):
            reversed_ids.add(parsed)
        elif isinstance(parsed, DamagedRecord):
            damaged.append(parsed)
        else:
            records.append(parsed)
    return records, reversed_ids, damaged


def _conflicting_ids(records: list[UndoRecord]) -> set[str]:
    seen: dict[str, UndoRecord] = {}
    return {
        rec.record_id
        for rec in records
        if replace(seen.setdefault(rec.record_id, rec), sequence_ns=rec.sequence_ns) != rec
    }


def load_active_history(
    history_file: Path,
    last_good_file: Path,
) -> tuple[tuple[UndoRecord, ...], tuple[DamagedRecord, ...]]:
    records, reversed_ids, damaged = load_entries_from(history_file)
    if damaged:
        damaged_paths = {path_key(entry.relative_path) for entry in damaged if entry.relative_path}
        found, copied_reversals, _ = load_entries_from(last_good_file)
        copies = [rec for rec in found if path_key(rec.relative_path) not in damaged_paths]
        records, reversed_ids = combine_in_order(records, copies), reversed_ids | copied_reversals
    conflicting = _conflicting_ids([rec for rec in records if rec.committed])
    damaged.extend(
        DamagedRecord(0, "another change has the same record ID", rec.record_id, rec.relative_path)
        for rec in records
        if rec.committed and rec.record_id in conflicting
    )
    unusable = reversed_ids | conflicting
    active = [rec for rec in records if rec.committed and rec.record_id not in unusable]
    active.reverse()
    return tuple(active), tuple(damaged)
