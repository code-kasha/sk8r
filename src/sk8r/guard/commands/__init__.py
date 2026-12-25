"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sk8r.guard.commands.context import ProtectedContext, build_protected_context
from sk8r.guard.commands.evaluate import check_command

if TYPE_CHECKING:
    from sk8r.guard.commands.risk import has_risky_command

__all__ = [
    "ProtectedContext",
    "build_protected_context",
    "check_command",
    "has_risky_command",
]


def __getattr__(name: str) -> object:
    if name == "has_risky_command":
        from sk8r.guard.commands.risk import has_risky_command

        globals()[name] = has_risky_command
        return has_risky_command
    raise AttributeError(f"module 'sk8r.guard.commands' has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
