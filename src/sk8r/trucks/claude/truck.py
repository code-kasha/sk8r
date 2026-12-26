"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/claude.md
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, ClassVar

from sk8r.core.errors import Sk8rError
from sk8r.trucks.claude.config import (
    LOCAL_SETTINGS_PATH,
    SETTINGS_PATH,
    SHELL_TOOL_MATCHER,
    SKILL_CONTENT,
    SKILL_PATH,
    WRITE_TOOL_MATCHER,
    guard_state,
    merge_settings,
    parse_settings,
)
from sk8r.trucks.shared.events import Event, Moment, Reply, find_moment
from sk8r.trucks.shared.installed_files import SettingsFile, SkillFile, read_installed
from sk8r.trucks.shared.standard import StandardTruck

_LONG_CONTEXT_SUFFIX = "[1m]"
_MOMENTS = {
    "PreToolUse": Moment.BEFORE_TOOL,
    "PostToolUse": Moment.AFTER_TOOL,
    "PostToolUseFailure": Moment.AFTER_TOOL,
    "SessionStart": Moment.CHAT_START,
}


def _input_text(event: Event, key: str) -> str | None:
    data = event.payload.get("tool_input")
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, str) else None


class ClaudeTruck(StandardTruck):
    """Claude Code. Its settings block an action when the hook program can't start."""

    name = "claude"
    title = "Claude Code"
    blocks_without_hook = True
    edit_tools = tuple(WRITE_TOOL_MATCHER.split("|"))
    command_tools = tuple(SHELL_TOOL_MATCHER.split("|"))
    stays_in_project = False
    missing_model = (
        "Claude Code did not report the active model.",
        "Ask the user to update to Claude Code 2.1.345 or later.",
    )
    setup_id = "hooks"
    files = (
        SettingsFile(SETTINGS_PATH, merge_settings, guard_state),
        SkillFile(SKILL_PATH, SKILL_CONTENT),
    )
    info: ClassVar[dict[str, object]] = {
        "events": list(_MOMENTS),
        "write_tool_matcher": WRITE_TOOL_MATCHER,
        "shell_tool_matcher": SHELL_TOOL_MATCHER,
    }

    def read_event(self, payload: dict[str, Any]) -> Event:
        """Claude Code names the project folder in an environment variable, also in a subfolder."""
        cwd, tool = payload.get("cwd"), payload.get("tool_name")
        cwd = cwd if isinstance(cwd, str) else ""
        project_dir = os.environ.get("CLAUDE_PROJECT_DIR", "")
        return Event(
            find_moment(_MOMENTS, payload.get("hook_event_name")),
            payload,
            tool=tool if isinstance(tool, str) else "",
            folder=project_dir if project_dir.strip() else cwd,
            cwd=Path(cwd) if cwd.strip() else None,
        )

    def edited_files(self, event: Event) -> tuple[str, ...]:
        """One absolute path for each edit."""
        key = "notebook_path" if event.tool == "NotebookEdit" else "file_path"
        path = _input_text(event, key) if event.tool in self.edit_tools else None
        return () if path is None else (path,)

    def model_names(self, event: Event) -> tuple[str, ...]:
        """The model ID, also without the suffix for a long context window."""
        model = event.payload.get("model")
        if not isinstance(model, str) or not model.strip():
            return ()
        return model, model.removesuffix(_LONG_CONTEXT_SUFFIX)

    def command_text(self, event: Event) -> str | None:
        """The command for Bash or PowerShell."""
        return _input_text(event, "command")

    def allow(self, event: Event) -> Reply:
        """An empty answer, so Claude Code still asks its own permission questions."""
        return Reply({})

    def deny(self, event: Event, reason: str) -> Reply:
        """Claude Code shows the reason to Claude."""
        return Reply(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        )

    def add_note(self, event: Event, note: str) -> Reply:
        """After a tool, exit code 2 is what makes Claude read the message."""
        if event.moment is Moment.AFTER_TOOL:
            return Reply(exit_code=2, error=f"{note}\n")
        return Reply({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": note}})

    def find_problem(self, root: Path) -> dict[str, str] | None:
        """Claude Code can switch all hooks off, and the local settings win."""
        path, settings = SETTINGS_PATH, read_installed(root, SETTINGS_PATH)[1]
        disabled = settings is not None and parse_settings(settings).get("disableAllHooks")
        try:
            local = read_installed(root, LOCAL_SETTINGS_PATH)[1]
            local_settings = {} if local is None else parse_settings(local, LOCAL_SETTINGS_PATH)
        except (Sk8rError, OSError) as error:
            return self.broken(
                f"Could not check the local Claude Code settings: {error}",
                LOCAL_SETTINGS_PATH,
                "Fix this file, then run Doctor again.",
            )
        if (choice := local_settings.get("disableAllHooks")) is not None:
            path, disabled = LOCAL_SETTINGS_PATH, choice
        if not disabled:
            return None
        return self.broken(
            "`disableAllHooks` is on, so Claude Code does not run the sk8r guard.",
            path,
            "Remove `disableAllHooks` or set it to false.",
        )
