"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-27
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
VALID_UNDO_KINDS = frozenset({"created", "modified", "appended", "deleted", "dir_created"})


def is_valid_sha256(value: object) -> bool:
    return isinstance(value, str) and bool(_SHA256_HEX_RE.match(value))


@dataclass(frozen=True)
class UndoRecord:
    record_id: str
    sequence_ns: int
    relative_path: str
    kind: str
    before_sha256: str | None
    after_sha256: str | None
    backup_name: str | None
    command: str
    committed: bool
    append_offset: int | None = None
    append_length: int | None = None
    append_sha256: str | None = None

    @property
    def is_bounded_append(self) -> bool:
        return (
            self.kind == "appended"
            and self.append_offset is not None
            and self.append_length is not None
            and is_valid_sha256(self.append_sha256)
        )


@dataclass(frozen=True)
class DamagedRecord:
    line_number: int
    reason: str
    raw_preview: str
    relative_path: str | None = None


@dataclass(frozen=True)
class UndoPlanItem:
    record: UndoRecord
    will_undo: bool
    reason: str | None = None
    backup_path: Path | None = None


@dataclass(frozen=True)
class UndoPlan:
    items: tuple[UndoPlanItem, ...]
    damaged: tuple[DamagedRecord, ...]
    project_root: Path | None = None
    state_dir: Path | None = None
    history_digest: str = ""
    older_count: int = 0

    @property
    def is_empty(self) -> bool:
        return len(self.items) == 0

    @property
    def actionable_count(self) -> int:
        return sum(1 for item in self.items if item.will_undo)


@dataclass(frozen=True)
class UndoOutcome:
    record: UndoRecord
    undone: bool
    reason: str | None = None
    backup_path: Path | None = None
    kept_path: Path | None = None


@dataclass(frozen=True)
class UndoResult:
    outcomes: tuple[UndoOutcome, ...]
    damaged: tuple[DamagedRecord, ...]
    cancelled: bool
    message: str

    @property
    def undone_count(self) -> int:
        return sum(1 for o in self.outcomes if o.undone)

    @property
    def left_count(self) -> int:
        return sum(1 for o in self.outcomes if not o.undone)
