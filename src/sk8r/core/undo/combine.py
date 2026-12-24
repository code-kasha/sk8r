"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import heapq
import os
import posixpath

from sk8r.core.undo.models import UndoRecord


def path_key(relative_path: str) -> str:
    key = posixpath.normpath(relative_path.replace("\\", "/"))
    return key.casefold() if os.name == "nt" else key


def combine_in_order(records: list[UndoRecord], copies: list[UndoRecord]) -> list[UndoRecord]:
    own_ids = {rec.record_id for rec in records}
    positions = {rec.record_id: index for index, rec in enumerate(copies)}
    combined: list[UndoRecord] = []
    waiting: list[UndoRecord] = []
    start = 0

    def add_until(end: int) -> None:
        missing = [copy for copy in copies[start:end] if copy.record_id not in own_ids]
        combined.extend(heapq.merge(waiting, missing, key=lambda rec: rec.sequence_ns))

    for rec in records:
        position = positions.get(rec.record_id, -1)
        if position < start:
            waiting.append(rec)
            continue
        add_until(position)
        combined.append(rec)
        waiting, start = [], position + 1
    add_until(len(copies))
    return combined
