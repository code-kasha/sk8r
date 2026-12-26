"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/records.md
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sk8r.core.records.models import (
    LogEntry,
    PulseState,
    PulseWarning,
    sanitize_display_text,
)

if TYPE_CHECKING:
    from sk8r.core.records.store import RecordsStore

__all__ = [
    "LogEntry",
    "PulseState",
    "PulseWarning",
    "RecordsStore",
    "sanitize_display_text",
]


def __getattr__(name: str) -> object:
    if name == "RecordsStore":
        from sk8r.core.records.store import RecordsStore

        globals()[name] = RecordsStore
        return RecordsStore
    raise AttributeError(f"module 'sk8r.core.records' has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
