"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, Claude Opus 5.5, Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import errno
import os
from pathlib import Path

from sk8r.core.errors import SymlinkRefusedError
from sk8r.core.paths import assert_safe_private_path
from sk8r.core.undo.history import parse_history_line
from sk8r.core.undo.models import UndoRecord

_TAIL_PROBE_BYTES = 64


class HistoryIdIndex:
    def __init__(self) -> None:
        self._ids: set[str] = set()
        self._offset: int = 0
        self._tail_probe: bytes = b""
        self._file_id: tuple[int, int] | None = None
        self._mtime_ns: int = 0
        self._loaded: bool = False
        self.full_scans: int = 0
        self.incremental_reads: int = 0

    def add(self, record_id: str) -> None:
        self._ids.add(record_id)

    def _reset(self) -> set[str]:
        self._ids.clear()
        self._offset = 0
        self._tail_probe = b""
        self._file_id = None
        self._mtime_ns = 0
        self._loaded = True
        return set()

    def _parse_chunk(self, chunk: bytes) -> int:
        if not chunk:
            return 0
        for idx, raw_line in enumerate(chunk.splitlines(), start=1):
            if not raw_line.strip():
                continue
            parsed = parse_history_line(idx, raw_line)
            if isinstance(parsed, UndoRecord) and parsed.committed:
                self._ids.add(parsed.record_id)
        last_nl = chunk.rfind(b"\n")
        return 0 if last_nl == -1 else last_nl + 1

    def _open_readonly(self, history_file: Path) -> int:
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
        state_dir = history_file.parent.parent
        assert_safe_private_path(state_dir, history_file, check_target=True)
        try:
            fd = self._open_readonly(history_file)
        except FileNotFoundError:
            return self._reset()
        except OSError:
            return set(self._ids)
        try:
            st = os.fstat(fd)
            file_id = (st.st_dev, st.st_ino)
            can_trust_ino = st.st_ino != 0
            with os.fdopen(fd, "rb", closefd=False) as handle:
                if (
                    self._loaded
                    and can_trust_ino
                    and self._file_id == file_id
                    and st.st_size >= self._offset
                ):
                    probe_len = len(self._tail_probe)
                    if probe_len > 0:
                        handle.seek(self._offset - probe_len)
                        boundary = handle.read(probe_len)
                    else:
                        boundary = b""
                    if boundary == self._tail_probe:
                        if st.st_size == self._offset and st.st_mtime_ns == self._mtime_ns:
                            return set(self._ids)
                        handle.seek(self._offset)
                        chunk = handle.read()
                        advanced = self._parse_chunk(chunk)
                        if advanced > 0:
                            self._offset += advanced
                            self._tail_probe = (self._tail_probe + chunk[:advanced])[-_TAIL_PROBE_BYTES:]
                        self._mtime_ns = st.st_mtime_ns
                        self.incremental_reads += 1
                        return set(self._ids)

                self._ids.clear()
                handle.seek(0)
                data = handle.read()
                self._offset = self._parse_chunk(data)
                self._tail_probe = data[: self._offset][-_TAIL_PROBE_BYTES:]
                self._file_id = file_id if can_trust_ino else None
                self._mtime_ns = st.st_mtime_ns
                self._loaded = True
                self.full_scans += 1
                return set(self._ids)
        except OSError:
            return set(self._ids)
        finally:
            os.close(fd)
