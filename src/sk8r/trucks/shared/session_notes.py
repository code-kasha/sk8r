"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

from abc import abstractmethod
from typing import ClassVar, final

from sk8r.core.errors import Sk8rError
from sk8r.trucks.shared.base import BaseTruck
from sk8r.trucks.shared.events import Event, Reply
from sk8r.trucks.shared.session_summary import session_summary


class SessionNotes(BaseTruck):
    """Gives a new chat the project's Pulse and its open handoffs."""

    note_intro: ClassVar[str] = "Project notes recorded by sk8r, for reference:\n"

    @abstractmethod
    def add_note(self, event: Event, note: str) -> Reply:
        """Tell the AI something when a chat starts."""

    @final
    def _project_note(self, event: Event) -> str:
        try:
            root = self.session_root(event)
            summary = session_summary(root) if root is not None else ""
        except (Sk8rError, OSError, ValueError):
            return ""
        return f"{self.note_intro}{summary}" if summary else ""
