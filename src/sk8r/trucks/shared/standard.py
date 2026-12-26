"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

from abc import abstractmethod

from sk8r.trucks.shared.command_guard import CommandGuard
from sk8r.trucks.shared.edit_guard import EditGuard
from sk8r.trucks.shared.events import Event, Reply
from sk8r.trucks.shared.project_files import ProjectFiles
from sk8r.trucks.shared.rule_watch import RuleWatch
from sk8r.trucks.shared.session_notes import SessionNotes


class StandardTruck(EditGuard, CommandGuard, RuleWatch, SessionNotes, ProjectFiles):
    """Everything put together. Most trucks start here.

    Fill in what differs in your AI tool. Your editor and Python name what is still missing.
    """

    @abstractmethod
    def add_note(self, event: Event, note: str) -> Reply:
        """Tell the AI something. `event.moment` says whether a tool just ran or a chat starts."""
