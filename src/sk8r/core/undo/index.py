"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, Claude Opus 5.5, Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import errno
import os
from pathlib import Path

from sk8r.core.errors import SymlinkRefusedError, UndoError, UnsafePathError
from sk8r.core.paths import assert_safe_private_path
from sk8r.core.undo.history import parse_history_line
from sk8r.core.undo.models import UndoRecord

_Stamp = tuple[int, int, int, int, int]


def _stamp(fd: int) -> _Stamp:
    st = os.fstat(fd)
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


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
        self._own_ids: set[str] = set()
        self._seen: _Stamp | None = None
        self.full_scans: int = 0

    def own_ids(self) -> set[str]:
        return set(self._own_ids)

    def _open_readonly(self, history_file: Path) -> int:
        assert_safe_private_path(history_file.parent.parent, history_file, check_target=True)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            return os.open(history_file, flags)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise SymlinkRefusedError(
                    f"sk8r: `{history_file}` is a symlink, which sk8r refuses.",
                    message_id="core.09d",
                ) from exc
            raise

    def sync(self, history_file: Path) -> set[str]:
        try:
            with os.fdopen(self._open_readonly(history_file), "rb") as handle:
                before = _stamp(handle.fileno())
                if before[1] != 0 and before == self._seen:
                    return set(self._ids)
                self._seen = None
                data = handle.read()
                unchanged = _stamp(handle.fileno()) == before and len(data) == before[2]
        except FileNotFoundError:
            self._ids, self._seen = set(), None
            return set()
        except OSError as exc:
            self._seen = None
            raise UndoError(
                f"sk8r: can't read undo history `{history_file}`: {exc}.",
                message_id="core.20k",
            ) from exc
        self._ids = _committed_ids(data)
        self._seen = before if unchanged else None
        self.full_scans += 1
        return set(self._ids)

    def note_append(self, history_file: Path, record_id: str, line: bytes) -> None:
        seen, self._seen = self._seen, None
        self._ids.add(record_id)
        self._own_ids.add(record_id)
        if seen is None:
            return
        try:
            with os.fdopen(self._open_readonly(history_file), "rb") as handle:
                now = _stamp(handle.fileno())
                if now[:2] != seen[:2] or now[2] - seen[2] not in (len(line), len(line) + 1):
                    return
                handle.seek(now[2] - len(line))
                if handle.read() == line:
                    self._seen = now
        except (OSError, UnsafePathError):
            return
