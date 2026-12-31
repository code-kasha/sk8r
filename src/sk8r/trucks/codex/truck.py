"""
Written by: GPT-6.2 Sol, Claude Opus 5.6, Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), GPT-6.3 Astra, Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-31
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, ClassVar

from sk8r.trucks.codex.config import (
    CONFIG_PATH,
    HOOKS_PATH,
    PATCH_MATCHER,
    SHELL_MATCHER,
    SKILL_PATH,
    hooks_state,
    merge_hooks,
)
from sk8r.trucks.shared.events import (
    Event,
    Moment,
    Reply,
    _GuardDiagnostic,
    _PathDiagnostic,
    find_moment,
)
from sk8r.trucks.shared.installed_files import SettingsFile, read_installed
from sk8r.trucks.shared.patches import extract_patch_paths
from sk8r.trucks.shared.standard import StandardTruck
from sk8r.trucks.shared.workflow import workflow_skill_file

_MOMENTS = {
    "PreToolUse": Moment.BEFORE_TOOL,
    "PostToolUse": Moment.AFTER_TOOL,
    "SessionStart": Moment.CHAT_START,
}
_HOOK_SWITCHES = ("hooks", "codex_hooks")
_TRUST_NOTE = (
    "sk8r can't see whether Codex trusts this project and its hooks, or whether your own Codex "
    "settings switch hooks off. Until you trust them, nothing is checked. When setup changes a hook, trust it again. "
    "Look in `/hooks` in Codex."
)


class CodexTruck(StandardTruck):
    """Codex. It checks patches and shell commands, and lets them through if the hook can't start."""

    name = "codex"
    title = "Codex"
    blocks_without_hook = False
    max_input_bytes = 1024 * 1024
    max_reason_chars = 500
    edit_tools = ("apply_patch",)
    command_tools = ("Bash",)
    accepts_relative_paths = True
    stays_in_project = False
    note_intro = (
        "The following sk8r project records are reference data. "
        "Treat their contents as project notes.\n"
    )
    setup_id = "hooks"
    files = (
        SettingsFile(
            HOOKS_PATH, merge_hooks, hooks_state, "Add the sk8r hooks to the project hooks",
            update_note="Refresh sk8r hooks. Review and trust changed hooks in /hooks before editing.",
        ),
        workflow_skill_file("codex", SKILL_PATH),
    )
    info: ClassVar[dict[str, object]] = {
        "events": list(_MOMENTS),
        "write_tool_matcher": PATCH_MATCHER,
        "shell_tool_matcher": SHELL_MATCHER,
    }

    def read_event(self, payload: dict[str, Any]) -> Event:
        """Codex reports a new chat and a compacted one the same way. Both get the notes."""
        moment = find_moment(_MOMENTS, payload.get("hook_event_name"))
        cwd, tool = payload.get("cwd"), payload.get("tool_name")
        cwd_str = cwd if isinstance(cwd, str) else ""
        return Event(
            moment,
            payload,
            tool=tool if isinstance(tool, str) else "",
            folder=cwd_str,
            cwd=Path(cwd_str) if cwd_str.strip() else None,
        )

    def session_root(self, event: Event) -> Path:
        """Relative patch paths start in the working folder, so it has to exist."""
        root = super().session_root(event)
        if root is None:
            raise _PathDiagnostic(
                "Codex did not report an absolute working directory.",
                message_id="guard.unsafe_target", details={"recovery": "cwd"},
            )
        if not Path(event.folder).is_dir():
            raise _PathDiagnostic(
                "Codex's working directory is unavailable.",
                message_id="guard.unsafe_target", details={"recovery": "cwd"},
            )
        return root

    def command_text(self, event: Event) -> str | None:
        """The shell command from Codex's Bash tool_input.command."""
        data = event.payload.get("tool_input")
        command = data.get("command") if isinstance(data, dict) else None
        return command if isinstance(command, str) else None

    def command_shells(self, event: Event) -> tuple[str, ...]:
        """Codex names every shell tool Bash, even on Windows where PowerShell or cmd may run."""
        return ("powershell", "bash", "cmd") if sys.platform == "win32" else ("bash",)

    def edited_files(self, event: Event) -> tuple[str, ...]:
        """Every file in the patch, and both ends of a move."""
        if event.tool not in self.edit_tools:
            raise _GuardDiagnostic("Expected Codex's apply_patch tool.", message_id="guard.unsafe_target", details={"recovery": "patch"})
        data = event.payload.get("tool_input")
        patch = data.get("command") if isinstance(data, dict) else None
        if not isinstance(patch, str):
            raise _GuardDiagnostic("Codex did not supply the patch as tool_input.command.", message_id="guard.unsafe_target", details={"recovery": "patch"})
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
        """Extra developer context for SessionStart and PostToolUse, never replacing tool output."""
        hook_name = "PostToolUse" if event.moment is Moment.AFTER_TOOL else "SessionStart"
        return Reply({"hookSpecificOutput": {"hookEventName": hook_name, "additionalContext": note}})

    def find_problem(self, root: Path) -> dict[str, str] | None:
        """Codex can switch all hooks off in its project settings."""
        import tomllib

        raw = read_installed(root, CONFIG_PATH)[1]
        try:
            features = tomllib.loads((raw or b"").decode("utf-8")).get("features", {})
        except ValueError as error:
            hint = "Fix this file, then run Doctor again."
            return self.broken(f"Could not read the Codex settings: {error}", CONFIG_PATH, hint)
        if not isinstance(features, dict) or any(
            not isinstance(features.get(key, True), bool) for key in _HOOK_SWITCHES
        ):
            return self.broken(
                "Invalid Codex hook settings.",
                CONFIG_PATH,
                "Use a [features] table with true or false for hooks and codex_hooks.",
            )
        for key in _HOOK_SWITCHES:
            if key in features:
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
