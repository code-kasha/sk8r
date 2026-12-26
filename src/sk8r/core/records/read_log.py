"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/core/records.md
"""

from __future__ import annotations

import os
from pathlib import Path

from sk8r.core.records.models import LogEntry, sanitize_display_text


def read_log_tail_bounded(
    log_file: Path,
    *,
    limit: int = 20,
    max_bytes: int = 65536,
) -> tuple[tuple[LogEntry, ...], bool]:
    if limit <= 0 or not log_file.exists():
        return (), False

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
            non_blank = sum(1 for line in bytes(collected).splitlines() if line.strip())
            if non_blank >= limit + (2 if position > 0 else 1):
                break

    decoded_lines = bytes(collected).decode("utf-8", errors="replace").splitlines()
    if position > 0 and decoded_lines:
        decoded_lines = decoded_lines[1:]
    raw_lines = [line for line in decoded_lines if line.strip()]
    has_more = len(raw_lines) > limit or position > 0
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
    return tuple(entries), has_more


def read_log_tail_action(
    log_file: Path,
    *,
    limit: int = 20,
    max_bytes: int = 65536,
) -> tuple[LogEntry, ...]:
    entries, _ = read_log_tail_bounded(log_file, limit=limit, max_bytes=max_bytes)
    return entries
