"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Grok 4.5, Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/antigravity.md
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, ClassVar

from sk8r.trucks.antigravity.config import (
    LEGACY_HOOKS_HASHES,
    LEGACY_MANIFEST_HASHES,
    OLD_HOOK_COMMAND,
    PLUGIN_HOOKS_REL,
    PLUGIN_MANIFEST_REL,
    PLUGIN_REL_DIR,
    PLUGIN_SKILL_REL,
    SHELL_TOOL_MATCHER,
    WRITE_TOOL_MATCHER,
    render_hooks_config,
    render_plugin_manifest,
)
from sk8r.trucks.antigravity.payload import (
    extract_command_line,
    extract_target_paths,
    find_command_cwd,
    find_hook_cwd,
    find_hook_folder,
)
from sk8r.trucks.shared.events import Event, Moment, Reply, _GuardDiagnostic, find_moment
from sk8r.trucks.shared.installed_files import HookFile, read_installed
from sk8r.trucks.shared.standard import StandardTruck
from sk8r.trucks.shared.targets import find_session_root
from sk8r.trucks.shared.workflow import workflow_skill_file

_MOMENTS = {
    "PreToolUse": Moment.BEFORE_TOOL,
    "PostInvocation": Moment.AFTER_TOOL,
    "SessionStart": Moment.CHAT_START,
}


class AntigravityTruck(StandardTruck):
    """Google Antigravity. It lets edits and commands through when the hook ends with an error code."""

    name = "antigravity"
    title = "Antigravity"
    blocks_without_hook = False
    edit_tools = tuple(WRITE_TOOL_MATCHER.split("|"))
    command_tools = (SHELL_TOOL_MATCHER,)
    accepts_relative_paths = True
    stays_in_project = False
    one_file_per_edit = True
    note_intro = ""
    setup_id = "plugin"
    files = (
        HookFile(
            PLUGIN_MANIFEST_REL,
            render_plugin_manifest().encode(),
            "Write the sk8r plugin manifest",
            previous_hashes=LEGACY_MANIFEST_HASHES,
        ),
        HookFile(
            PLUGIN_HOOKS_REL,
            render_hooks_config().encode(),
            "Write the sk8r plugin hooks",
            previous_hashes=LEGACY_HOOKS_HASHES,
        ),
        workflow_skill_file("antigravity", PLUGIN_SKILL_REL),
    )
    info: ClassVar[dict[str, object]] = {
        "plugin_dir": PLUGIN_REL_DIR,
        "write_tool_matcher": WRITE_TOOL_MATCHER,
        "shell_tool_matcher": SHELL_TOOL_MATCHER,
        "events": list(_MOMENTS),
        "auto_model_policy": "deny protected/forbidden/unverified paths; ask on modelName=auto",
    }

    def installed_hook_command(self, root: Path) -> str:
        """Plugins from 0.4.0 to 0.5.0 start the program under its old name."""
        hooks = read_installed(root, PLUGIN_HOOKS_REL)[1] or b""
        return OLD_HOOK_COMMAND if f'"{OLD_HOOK_COMMAND}"'.encode() in hooks else self.hook_command

    def read_event(self, payload: dict[str, Any]) -> Event:
        """The working folder as Antigravity reports it. Without one, relative targets stay unclear."""
        moment = find_moment(_MOMENTS, payload.get("hookEventName"))
        if moment is not Moment.BEFORE_TOOL:
            return Event(moment, payload)
        call = payload.get("toolCall")
        name = call.get("name") if isinstance(call, dict) else None
        tool = name if isinstance(name, str) else ""
        cwd = find_command_cwd(payload) if tool in self.command_tools else find_hook_cwd(payload)
        return Event(moment, payload, tool=tool, cwd=cwd)

    def session_root(self, event: Event) -> Path | None:
        """The project of the working folder, or of an open workspace when there is none."""
        folder = find_hook_folder(event.payload)
        return None if folder is None else find_session_root(str(folder))

    def command_text(self, event: Event) -> str | None:
        """The shell command from run_command's CommandLine argument."""
        return extract_command_line(event.payload)

    def command_shell(self, event: Event) -> str:
        """PowerShell on Windows; POSIX shell on Linux and macOS."""
        return "powershell" if sys.platform == "win32" else "bash"

    def edited_files(self, event: Event) -> tuple[str, ...]:
        """The path arguments. They all have to name the same file."""
        if self.session_root(event) is None:
            raise _GuardDiagnostic("could not resolve a workspace directory from the hook payload.", message_id="guard.unsafe_target", details={"recovery": "cwd"})
        call = event.payload.get("toolCall")
        arguments = call.get("args") if isinstance(call, dict) else None
        if not isinstance(arguments, dict):
            raise _GuardDiagnostic("write tool call is missing structured arguments; refusing unverified write.", message_id="guard.unsafe_target")
        return extract_target_paths(arguments)

    def model_names(self, event: Event) -> tuple[str, ...]:
        """The model name, or `auto` when Antigravity picks one."""
        model = event.payload.get("modelName")
        return (model.strip(),) if isinstance(model, str) and model.strip() else ()

    def is_auto_model(self, event: Event) -> bool:
        """Antigravity says `auto` and doesn't tell which model it picked."""
        return any(name.lower() == "auto" for name in self.model_names(event))

    def allow(self, event: Event) -> Reply:
        """Antigravity needs a clear yes."""
        return Reply({"decision": "allow"})

    def deny(self, event: Event, reason: str) -> Reply:
        """Antigravity shows the reason to the AI."""
        return Reply({"decision": "deny", "reason": reason})

    def ask(self, event: Event) -> Reply:
        """Antigravity asks the person, unless they chose to always allow it."""
        return Reply(
            {
                "decision": "ask",
                "reason": (
                    "sk8r: Antigravity is using modelName='auto'. Confirm this write or switch "
                    "to a named model listed under [teammates] in sk8r.toml."
                ),
            }
        )

    def failed(self, error: Exception) -> Reply:
        """An error code would let the edit through, so this answers with a denial instead."""
        return Reply(
            {
                "decision": "deny",
                "reason": self.failure_reason(),
            }
        )

    def add_note(self, event: Event, note: str) -> Reply:
        """A system message for a new chat."""
        return Reply({"injectSteps": [{"systemMessage": {"systemMessage": note}}]})
