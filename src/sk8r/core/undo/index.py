"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, Claude Opus 5.5, Gemini Helium (High), GPT-6.3 Astra
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from sk8r.core.errors import UndoError
from sk8r.core.paths import assert_safe_private_path
from sk8r.core.safewrite.snapshot import read_regular_bytes
from sk8r.core.undo.history import parse_history_line
from sk8r.core.undo.models import UndoRecord


def _committed_ids(data: bytes) -> set[str]:
    ids: set[str] = set()
    for idx, raw_line in enumerate(data.splitlines(), start=1):
        if raw_line.strip():
            parsed = parse_history_line(idx, raw_line)
            if isinstance(parsed, UndoRecord) and parsed.committed:
                ids.add(parsed.record_id)
    return ids


class HistoryIdIndex:
    def __init__(self) -> None:
        self._ids: set[str] = set()
        self._length: int = 0
        self._digest: bytes | None = None
        self.full_scans: int = 0

    def sync(self, history_file: Path) -> set[str]:
        assert_safe_private_path(history_file.parent.parent, history_file, check_target=True)
        try:
            data = read_regular_bytes(history_file)
        except FileNotFoundError:
            data = b""
        except OSError as exc:
            raise UndoError(
                f"sk8r: can't read undo history `{history_file}`: {exc}.",
                message_id="core.20k",
            ) from exc
        checked = hashlib.sha256(data[: self._length])
        if len(data) < self._length or checked.digest() != self._digest:
            self._ids, self._length = set(), 0
            checked = hashlib.sha256()
            self.full_scans += 1
        complete = max(self._length, data.rfind(b"\n") + 1)
        self._ids |= _committed_ids(data[self._length : complete])
        checked.update(data[self._length : complete])
        self._length, self._digest = complete, checked.digest()
        return self._ids | _committed_ids(data[complete:])
