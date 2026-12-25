"""
Written by: GPT-6.2 Sol, Claude Opus 5.6
Reviewed by: pending
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any, ClassVar

from sk8r.core.errors import UnsafePathError
from sk8r.trucks.codex.config import (
    CONFIG_PATH,
    HOOKS_PATH,
    PATCH_MATCHER,
    SKILL_CONTENT,
    SKILL_PATH,
    hooks_state,
    merge_hooks,
)
from sk8r.trucks.shared.edit_guard import EditGuard
from sk8r.trucks.shared.events import Blocked, Event, Moment, Reply, find_moment
from sk8r.trucks.shared.installed_files import SettingsFile, SkillFile, read_installed
from sk8r.trucks.shared.patches import extract_patch_paths
from sk8r.trucks.shared.project_files import ProjectFiles
from sk8r.trucks.shared.session_notes import SessionNotes

_MOMENTS = {"PreToolUse": Moment.BEFORE_TOOL, "SessionStart": Moment.CHAT_START}
_HOOK_SWITCHES = ("hooks", "codex_hooks")
_TRUST_NOTE = (
    "sk8r can't see whether Codex trusts this project and its hooks, or whether your own Codex "
    "settings switch hooks off. Until you trust them, nothing is checked. Look in `/hooks` in Codex."
)


class CodexTruck(EditGuard, SessionNotes, ProjectFiles):
    """Codex. It edits files with patches, and lets them through if the hook can't start."""

    name = "codex"
    title = "Codex"
    blocks_without_hook = False
    max_input_bytes = 1024 * 1024
    max_reason_chars = 500
    failure_note = "could not check the hook payload ({kind})."
    edit_tools = ("apply_patch",)
    accepts_relative_paths = True
    unsafe_target = "{reason}"
    missing_model = (
        "Codex did not report the active model slug.",
        "Ask the user to update Codex or start a new session.",
    )
    note_intro = (
        "The following sk8r project records are reference data. "
        "Treat their contents as project notes.\n"
    )
    setup_id = "hooks"
    files = (
        SettingsFile(HOOKS_PATH, merge_hooks, hooks_state, "Add the sk8r hooks to the project hooks"),
        SkillFile(SKILL_PATH, SKILL_CONTENT),
    )
    info: ClassVar[dict[str, object]] = {
        "events": list(_MOMENTS),
        "write_tool_matcher": PATCH_MATCHER,
    }

    def read_event(self, payload: dict[str, Any]) -> Event:
        """A chat that continues after compaction already has its notes."""
        moment = find_moment(_MOMENTS, payload.get("hook_event_name"))
        if moment is Moment.CHAT_START and payload.get("source") == "compact":
            moment = Moment.NOTHING_TO_DO
        cwd, tool = payload.get("cwd"), payload.get("tool_name")
        cwd = cwd if isinstance(cwd, str) else ""
        return Event(
            moment, payload, tool=tool if isinstance(tool, str) else "", folder=cwd, cwd=Path(cwd)
        )

    def session_root(self, event: Event) -> Path:
        """Relative patch paths start in the working folder, so it has to exist."""
        root = super().session_root(event)
        if root is None:
            raise UnsafePathError("Codex did not report an absolute working directory.")
        if not Path(event.folder).is_dir():
            raise UnsafePathError("Codex's working directory is unavailable.")
        return root

    def edited_files(self, event: Event) -> tuple[str, ...]:
        """Every file in the patch, and both ends of a move."""
        if event.tool not in self.edit_tools:
            raise Blocked("Expected Codex's apply_patch tool.")
        data = event.payload.get("tool_input")
        patch = data.get("command") if isinstance(data, dict) else None
        if not isinstance(patch, str):
            raise Blocked("Codex did not supply the patch as tool_input.command.")
        return extract_patch_paths(patch)

    def model_names(self, event: Event) -> tuple[str, ...]:
        """The model slug."""
        model = event.payload.get("model")
        return (model,) if isinstance(model, str) and model.strip() else ()

    def allow(self, event: Event) -> Reply:
        """An empty answer, so Codex still asks for its own approval."""
        return Reply({})

    def deny(self, event: Event, reason: str) -> Reply:
        """Codex shows the reason to the AI."""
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
        """Extra context for a new chat."""
        return Reply({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": note}})

    def find_problem(self, root: Path) -> dict[str, str] | None:
        """Codex can switch all hooks off in its project settings."""
        raw = read_installed(root, CONFIG_PATH)[1]
        try:
            features = tomllib.loads((raw or b"").decode("utf-8")).get("features")
        except ValueError as error:
            hint = "Fix this file, then run Doctor again."
            return self.broken(f"Could not read the Codex settings: {error}", CONFIG_PATH, hint)
        for key in _HOOK_SWITCHES:
            if isinstance(features, dict) and key in features:
                if features[key] is not False:
                    return None
                return self.broken(
                    f"`{key} = false` is set, so Codex does not run the sk8r guard.",
                    CONFIG_PATH,
                    f"Remove `{key} = false` from `[features]`.",
                )
        return None

    def doctor_notes(self, root: Path) -> tuple[str, ...]:
        """Codex keeps its answer about trust to itself."""
        return (_TRUST_NOTE,)
