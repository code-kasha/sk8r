"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from sk8r.core.errors import UndoError
from sk8r.core.undo.models import VALID_UNDO_KINDS, DamagedRecord, UndoRecord
from sk8r.core.undo.verify import validate_committed_integrity


def history_digest(history_file: Path, last_good_file: Path) -> str:
    hasher = hashlib.sha256()
    for path in (history_file, last_good_file):
        if path.exists():
            try:
                data = path.read_bytes()
            except OSError:
                hasher.update(b"err:")
                continue
            hasher.update(b"1:")
            hasher.update(str(len(data)).encode("ascii"))
            hasher.update(b":")
            hasher.update(data)
        else:
            hasher.update(b"0:")
    return hasher.hexdigest()


def parse_history_line(idx: int, raw_line: bytes) -> UndoRecord | str | DamagedRecord:
    preview = raw_line[:80].decode("utf-8", errors="replace")
    try:
        obj = json.loads(raw_line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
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


def append_history_jsonl(
    undo_dir: Path,
    history_file: Path,
    last_good_file: Path,
    payload: dict[str, Any],
) -> None:
    line = (json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n").encode()
    try:
        undo_dir.mkdir(parents=True, exist_ok=True)
        for target_file in (history_file, last_good_file):
            needs_nl = False
            if target_file.exists():
                with target_file.open("rb") as probe:
                    probe.seek(0, os.SEEK_END)
                    if probe.tell() > 0:
                        probe.seek(-1, os.SEEK_END)
                        needs_nl = probe.read(1) != b"\n"
            with target_file.open("ab") as handle:
                handle.write((b"\n" + line) if needs_nl else line)
                handle.flush()
                os.fsync(handle.fileno())
    except OSError as exc:
        raise UndoError(
            "sk8r: can't write the undo history in the project's `.git` folder. Let your chat write in the project, `.git` included, or run the command in a terminal.",
            message_id="core.20k",
        ) from exc


def load_entries_from(path: Path) -> tuple[list[UndoRecord], set[str], list[DamagedRecord]]:
    records: list[UndoRecord] = []
    reversed_ids: set[str] = set()
    damaged: list[DamagedRecord] = []
    if not path.exists():
        return records, reversed_ids, damaged
    try:
        raw_lines = path.read_bytes().splitlines()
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


def load_active_history(
    history_file: Path,
    last_good_file: Path,
) -> tuple[tuple[UndoRecord, ...], tuple[DamagedRecord, ...]]:
    records, reversed_ids, damaged = load_entries_from(history_file)
    if (
        not records
        and damaged
        and last_good_file.exists()
        and not any(d.relative_path for d in damaged)
    ):
        records, reversed_ids, _ = load_entries_from(last_good_file)
    active = [rec for rec in records if rec.committed and rec.record_id not in reversed_ids]
    active.reverse()
    return tuple(active), tuple(damaged)
