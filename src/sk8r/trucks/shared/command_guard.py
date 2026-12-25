"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Grok 4.5
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

from abc import abstractmethod
from pathlib import Path
from typing import Any, ClassVar, final

from sk8r.core.errors import UnsafePathError
from sk8r.guard.commands import check_command
from sk8r.trucks.shared.base import BaseTruck
from sk8r.trucks.shared.events import Event
from sk8r.trucks.shared.protected_files import GUARD_FILES, is_guard_path
from sk8r.trucks.shared.writes import Refusal


class CommandGuard(BaseTruck):
    """Checks delete and move commands before they run.

    Fill in which tools run commands, and where the command is.
    """

    command_tools: ClassVar[tuple[str, ...]]
    _needs: ClassVar[dict[str, Any]] = {"command_tools": str}

    @abstractmethod
    def command_text(self, event: Event) -> str | None:
        """The command as the AI wrote it, or None if it can't be read."""

    def command_shell(self, event: Event) -> str:
        """The language of the command: "bash" or "powershell"."""
        return "powershell" if event.tool.lower() in ("powershell", "pwsh") else "bash"

    @final
    def is_command(self, event: Event) -> bool:
        """Whether this call runs a shell command."""
        return event.tool in self.command_tools

    @final
    def _refuse_command(self, event: Event) -> Refusal | None:
        command = self.command_text(event)
        if not isinstance(command, str):
            return Refusal("could not read the shell command.")
        try:
            root = self.session_root(event)
        except (UnsafePathError, OSError):
            root = None
        own = self._own_files()
        names = {name.casefold() for name in own}
        decision = check_command(
            command,
            shell=self.command_shell(event),
            cwd=event.cwd or (Path(event.folder) if event.folder.strip() else Path.cwd()),
            project_root=root,
            protected_files=(*GUARD_FILES, *own),
            is_guard_path=lambda path: is_guard_path(path) or path.casefold() in names,
        )
        return None if decision.allowed else Refusal(decision.reason, decision.next_step)
