"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import os
import sys
from abc import abstractmethod
from pathlib import Path
from typing import Any, final

from sk8r.core.errors import Sk8rError
from sk8r.trucks.shared.base import BaseTruck
from sk8r.trucks.shared.events import Event, Reply
from sk8r.trucks.shared.protected_files import GUARD_FILES


class RuleWatch(BaseTruck):
    """Tells the AI when a command changed the project's rules, so it can tell the person."""

    @abstractmethod
    def add_note(self, event: Event, note: str) -> Reply:
        """Tell the AI something. `event.moment` says whether a tool just ran or a chat starts."""

    def _watched_root(self, event: Event) -> Path | None:
        root = self.session_root(event)
        if root is None or not any(os.path.lexists(root / name) for name in ("sk8r.toml", ".git")):
            return None
        return root

    @final
    def _rule_change(self, event: Event) -> str:
        if event.tool in getattr(self, "edit_tools", ()):
            return ""
        root = self._watched_root(event)
        if root is None:
            return ""
        changed = sys.modules[__name__].check_rule_changes(root, (*GUARD_FILES, *self._own_files()))
        if not changed:
            return ""
        return (
            f"sk8r: project rule files changed after the last command ({', '.join(changed)}). "
            "Tell the user so they can verify whether they made the change."
        )

    @final
    def _rule_note(self, event: Event) -> str:
        try:
            root = self._watched_root(event)
            if root is None:
                return ""
            mod = sys.modules[__name__]
            mod.record_rule_state(root, (*GUARD_FILES, *self._own_files()))
            drifted = mod.check_session_rules(root)
        except (Sk8rError, OSError, ValueError):
            return ""
        if not drifted:
            return ""
        return (
            f"sk8r notice: The committed version in Git differs for {', '.join(drifted)}. "
            "Tell the user so they can review or commit the change."
        )


def __getattr__(name: str) -> Any:
    if name in ("check_rule_changes", "check_session_rules", "record_rule_state"):
        from sk8r.guard import watch

        value = getattr(watch, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
