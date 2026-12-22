"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/records.md
"""

from __future__ import annotations

import os
from pathlib import Path

from sk8r.core.records.models import LogEntry, sanitize_display_text


def read_log_tail_action(
    log_file: Path,
    *,
    limit: int = 20,
    max_bytes: int = 65536,
) -> tuple[LogEntry, ...]:
    if limit <= 0 or not log_file.exists():
        return ()

    chunk_size = min(4096, max(256, max_bytes))
    collected = bytearray()
    bytes_read = 0
    with log_file.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        position = handle.tell()
        while position > 0 and bytes_read < max_bytes:
            step = min(chunk_size, position, max_bytes - bytes_read)
            position -= step
            handle.seek(position)
            chunk = handle.read(step)
            collected[0:0] = chunk
            bytes_read += len(chunk)
            if collected.count(b"\n") >= limit + 1:
                break

    raw_lines = [line for line in bytes(collected).decode("utf-8", errors="replace").splitlines() if line.strip()]
    if position > 0 and raw_lines:
        raw_lines = raw_lines[1:]
    entries: list[LogEntry] = []
    for raw in raw_lines[-limit:]:
        stripped = raw.removeprefix("- ")
        parts = [part.strip() for part in stripped.split("|", 3)]
        if len(parts) == 4:
            entries.append(
                LogEntry(
                    timestamp=parts[0],
                    record_id=parts[1],
                    actor=parts[2],
                    message=sanitize_display_text(parts[3]),
                )
            )
        else:
            entries.append(
                LogEntry(
                    timestamp="",
                    record_id="",
                    actor="",
                    message=sanitize_display_text(stripped),
                )
            )
    return tuple(entries)
