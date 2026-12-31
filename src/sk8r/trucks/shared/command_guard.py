"""
Written by: Claude Opus 5.6, Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Grok 4.5, Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import os
import sys
from abc import abstractmethod
from pathlib import Path
from typing import Any, ClassVar, final

from sk8r.core.errors import UnsafePathError
from sk8r.trucks.shared.base import BaseTruck
from sk8r.trucks.shared.events import Event, _GuardDiagnostic, is_list_of
from sk8r.trucks.shared.explanations import Refusal, from_decision
from sk8r.trucks.shared.protected_files import GUARD_FILES, is_guard_path
from sk8r.trucks.shared.targets import find_session_root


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

    def command_shells(self, event: Event) -> tuple[str, ...]:
        """The languages to check the command under. One refusal is enough."""
        return (self.command_shell(event),)

    @final
    def is_command(self, event: Event) -> bool:
        """Whether this call runs a shell command."""
        return event.tool in self.command_tools

    @final
    def _refuse_command(self, event: Event) -> Refusal | None:
        command = self.command_text(event)
        if not isinstance(command, str):
            return Refusal("Could not read the shell command.", "Provide an explicit command.", message_id="guard.unclear_command_target")
        if not command.strip():
            return None
        shells = self.command_shells(event)
        if not is_list_of(shells, str) or not shells:
            raise _GuardDiagnostic(
                "this truck has a mistake. `command_shells()` has to return a list of text, such as ('bash',)."
            )
        mod = sys.modules[__name__]
        check_command = mod.check_command
        same_path = mod.same_path

        try:
            root = self.session_root(event)
        except (UnsafePathError, OSError):
            root = None
        raw_cwd = event.cwd
        valid_cwd = raw_cwd if raw_cwd is not None and raw_cwd.is_absolute() and raw_cwd.is_dir() else None
        cwd = valid_cwd if valid_cwd is not None else (root if root is not None else Path(os.path.abspath(os.sep)))
        roots: list[Path | None] = [root]
        if valid_cwd is not None:
            try:
                cwd_root = find_session_root(str(valid_cwd))
            except (UnsafePathError, OSError):
                cwd_root = None
            if cwd_root is not None and (root is None or not same_path(cwd_root, root)):
                roots.append(cwd_root)
        own = self._own_files()
        names = {name.casefold() for name in own}
        for idx, shell in enumerate(dict.fromkeys(shells)):
            low = shell.lower()
            norm = "cmd" if low in ("cmd", "cmd.exe") else ("powershell" if low in ("powershell", "pwsh") else "bash")
            for project_root in roots:
                decision = check_command(
                    command,
                    shell=norm,
                    cwd=cwd,
                    project_root=project_root,
                    protected_files=(*GUARD_FILES, *own),
                    is_guard_path=lambda path: is_guard_path(path) or path.casefold() in names,
                    cwd_known=valid_cwd is not None,
                )
                if not decision.allowed:
                    if idx == 0 or decision.code == "protected_command_target":
                        return from_decision(decision)
                    if mod.has_risky_command(command, shell=norm):
                        return from_decision(decision)
        return None


def __getattr__(name: str) -> Any:
    if name == "check_command":
        from sk8r.guard.commands import check_command

        globals()[name] = check_command
        return check_command
    if name == "has_risky_command":
        from sk8r.guard.commands.risk import has_risky_command

        globals()[name] = has_risky_command
        return has_risky_command
    if name == "same_path":
        from sk8r.guard.commands.context import same_path

        globals()[name] = same_path
        return same_path
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
