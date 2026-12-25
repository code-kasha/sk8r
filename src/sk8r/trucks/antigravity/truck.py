"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High), Grok 4.5
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/antigravity.md
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from sk8r.trucks.antigravity.config import (
    PLUGIN_HOOKS_REL,
    PLUGIN_MANIFEST_REL,
    PLUGIN_REL_DIR,
    PLUGIN_SKILL_REL,
    SKILL_MARKDOWN,
    WRITE_TOOL_MATCHER,
    render_hooks_config,
    render_plugin_manifest,
)
from sk8r.trucks.antigravity.payload import (
    extract_target_paths,
    find_hook_cwd,
    find_hook_folder,
)
from sk8r.trucks.shared.edit_guard import EditGuard
from sk8r.trucks.shared.events import Blocked, Event, Moment, Reply, find_moment
from sk8r.trucks.shared.installed_files import HookFile, SkillFile
from sk8r.trucks.shared.project_files import ProjectFiles
from sk8r.trucks.shared.session_notes import SessionNotes
from sk8r.trucks.shared.targets import find_session_root

_MOMENTS = {"PreToolUse": Moment.BEFORE_TOOL, "SessionStart": Moment.CHAT_START}


class AntigravityTruck(EditGuard, SessionNotes, ProjectFiles):
    """Google Antigravity. It lets edits through when the hook ends with an error code."""

    name = "antigravity"
    title = "Antigravity"
    blocks_without_hook = False
    edit_tools = tuple(WRITE_TOOL_MATCHER.split("|"))
    accepts_relative_paths = True
    stays_in_project = False
    one_file_per_edit = True
    unsafe_target = "unsafe write target: {reason}"
    missing_model = (
        "missing, null, or non-string modelName in hook payload.",
        "Ask the user to update Antigravity or start a new session.",
    )
    note_intro = ""
    setup_id = "plugin"
    files = (
        HookFile(PLUGIN_MANIFEST_REL, render_plugin_manifest().encode(), "Write the sk8r plugin manifest"),
        HookFile(PLUGIN_HOOKS_REL, render_hooks_config().encode(), "Write the sk8r plugin hooks"),
        SkillFile(PLUGIN_SKILL_REL, SKILL_MARKDOWN.encode()),
    )
    info: ClassVar[dict[str, object]] = {
        "plugin_dir": PLUGIN_REL_DIR,
        "write_tool_matcher": WRITE_TOOL_MATCHER,
        "events": list(_MOMENTS),
        "auto_model_policy": "deny protected/forbidden/unverified paths; ask on modelName=auto",
    }

    def read_event(self, payload: dict[str, Any]) -> Event:
        """The working folder as Antigravity reports it. Without one, a relative path is refused."""
        moment = find_moment(_MOMENTS, payload.get("hookEventName"))
        if moment is Moment.CHAT_START:
            return Event(moment, payload)
        call = payload.get("toolCall")
        name = call.get("name") if isinstance(call, dict) else None
        return Event(moment, payload, tool=name if isinstance(name, str) else "", cwd=find_hook_cwd(payload))

    def session_root(self, event: Event) -> Path | None:
        """The project of the working folder, or of an open workspace when there is none."""
        folder = find_hook_folder(event.payload)
        return None if folder is None else find_session_root(str(folder))

    def edited_files(self, event: Event) -> tuple[str, ...]:
        """The path arguments. They all have to name the same file."""
        if self.session_root(event) is None:
            raise Blocked("could not resolve a workspace directory from the hook payload.")
        call = event.payload.get("toolCall")
        arguments = call.get("args") if isinstance(call, dict) else None
        if not isinstance(arguments, dict):
            raise Blocked("write tool call is missing structured arguments; refusing unverified write.")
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
                "reason": self.clean_reason(f"hook failed safely ({type(error).__name__}): {error}"),
            }
        )

    def add_note(self, event: Event, note: str) -> Reply:
        """A system message for a new chat."""
        return Reply({"injectSteps": [{"systemMessage": {"systemMessage": note}}]})
