"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, ClassVar

from sk8r.core.errors import UnsafePathError
from sk8r.trucks.opencode.config import (
    LEGACY_PLUGIN_HASHES,
    PLUGIN_CONTENT,
    PLUGIN_PATH,
    SHELL_TOOLS,
    SKILL_PATH,
    WRITE_TOOLS,
)
from sk8r.trucks.opencode.doctor import find_disabled_plugin
from sk8r.trucks.shared.events import (
    Blocked,
    Event,
    Moment,
    Reply,
    _GuardDiagnostic,
    _PathDiagnostic,
    find_moment,
)
from sk8r.trucks.shared.installed_files import HookFile
from sk8r.trucks.shared.patches import extract_patch_paths
from sk8r.trucks.shared.standard import StandardTruck
from sk8r.trucks.shared.workflow import workflow_skill_file

_PATH_KEYS = ("path", "filePath", "file_path")
_PATCH_KEYS = ("patchText", "patch", "command", "input")
_POWERSHELL_SHELLS = frozenset({"pwsh", "powershell"})
_CMD_SHELLS = frozenset({"cmd"})
_BASH_SHELLS = frozenset({"bash", "sh", "zsh", "dash", "fish", "ash", "ksh", "mksh"})
_MOMENTS = {
    "tool.execute.before": Moment.BEFORE_TOOL,
    "shell.create.before": Moment.BEFORE_TOOL,
    "tool.execute.after": Moment.AFTER_TOOL,
    "session.context": Moment.CHAT_START,
}


def _existing_abs_dir(raw: Any) -> Path | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    folder = Path(raw)
    return folder if folder.is_absolute() and folder.is_dir() else None


def _command_cwd(payload: dict[str, Any], event_name: Any) -> Path | None:
    if event_name == "tool.execute.before":
        data = payload.get("input")
        if isinstance(data, dict) and "workdir" in data and data["workdir"] is not None:
            return _existing_abs_dir(data["workdir"])
    return _existing_abs_dir(payload.get("cwd"))


def _all_strs(data: Any, keys: tuple[str, ...]) -> tuple[str, ...]:
    if not isinstance(data, dict):
        return ()
    found: list[str] = []
    for key in keys:
        if key not in data or data[key] is None:
            continue
        value = data[key]
        if not isinstance(value, str) or not value.strip():
            raise UnsafePathError(f"Expected `{key}` to be a non-empty string.")
        found.append(value)
    return tuple(dict.fromkeys(found))


def _multiedit_paths(data: Any) -> tuple[str, ...]:
    top_paths = _all_strs(data, _PATH_KEYS)
    paths = list(top_paths)
    edits = data.get("edits", []) if isinstance(data, dict) else []
    if not isinstance(edits, list):
        raise UnsafePathError("Expected multiedit `edits` to be a list.")
    for item in edits:
        if not isinstance(item, dict):
            raise UnsafePathError("Expected each multiedit entry to be an object.")
        item_paths = _all_strs(item, _PATH_KEYS)
        if not item_paths and not top_paths:
            raise UnsafePathError("A multiedit entry is missing a target file path.")
        paths.extend(item_paths)
    return tuple(dict.fromkeys(paths))


def _patch_paths(data: Any) -> tuple[str, ...]:
    texts = (data,) if isinstance(data, str) and data.strip() else _all_strs(data, _PATCH_KEYS)
    return tuple(dict.fromkeys(path for text in texts for path in extract_patch_paths(text)))


class OpenCodeTruck(StandardTruck):
    """OpenCode v2. A small plugin checks edits and shell commands, and blocks if the hook can't run."""

    name = "opencode"
    title = "OpenCode"
    blocks_without_hook = True
    sees_every_tool = True
    max_input_bytes = 1024 * 1024
    edit_tools = WRITE_TOOLS
    command_tools = SHELL_TOOLS
    accepts_relative_paths = True
    stays_in_project = False
    setup_id = "plugin"
    files = (
        HookFile(
            PLUGIN_PATH,
            PLUGIN_CONTENT,
            "Write the sk8r guard and session-context plugin",
            previous_hashes=LEGACY_PLUGIN_HASHES,
        ),
        workflow_skill_file("opencode", SKILL_PATH),
    )
    info: ClassVar[dict[str, object]] = {
        "hooks": [
            "session.context",
            "session.compaction",
            "shell.create.before",
            "tool.execute.before",
            "tool.execute.after",
        ],
        "write_tools": list(WRITE_TOOLS),
        "shell_tools": list(SHELL_TOOLS),
    }

    def read_event(self, payload: dict[str, Any]) -> Event:
        """The plugin's own format. Uses the shell's own folder when OpenCode reports one."""
        event_name = payload.get("event")
        moment = find_moment(_MOMENTS, event_name)
        raw_cwd, tool = payload.get("cwd"), payload.get("tool")
        tool_name = "shell" if event_name == "shell.create.before" else (tool.lower() if isinstance(tool, str) else "")
        folder = raw_cwd if moment is Moment.CHAT_START else payload.get("worktree") or raw_cwd
        is_edit = tool_name in self.edit_tools or payload.get("permission") == "edit"
        resolved_tool = "shell" if payload.get("permission") == "shell" and not is_edit else tool_name
        is_cmd = moment is Moment.BEFORE_TOOL and resolved_tool in self.command_tools
        cwd = (
            _command_cwd(payload, event_name)
            if is_cmd
            else (Path(raw_cwd) if isinstance(raw_cwd, str) and raw_cwd.strip() else None)
        )
        return Event(
            moment,
            payload,
            tool=resolved_tool,
            folder=folder if isinstance(folder, str) else "",
            cwd=cwd,
            edits_files=payload.get("permission") == "edit",
        )

    def command_text(self, event: Event) -> str | None:
        """The command string from OpenCode's shell hook or tool input."""
        data = event.payload.get("input")
        value = data.get("command") if isinstance(data, dict) else event.payload.get("command")
        return value if isinstance(value, str) else None

    def command_shells(self, event: Event) -> tuple[str, ...]:
        """Use the shell executable OpenCode reports; fall back strictly when it isn't known."""
        raw_shell = event.payload.get("shell")
        if isinstance(raw_shell, str) and raw_shell.strip():
            base = re.split(r"[\\/]", raw_shell.strip())[-1].lower().removesuffix(".exe")
            if base in _POWERSHELL_SHELLS:
                return ("powershell",)
            if base in _CMD_SHELLS:
                return ("cmd",)
            if base in _BASH_SHELLS:
                return ("bash",)
        return ("powershell", "bash") if sys.platform == "win32" else ("bash",)

    def edited_files(self, event: Event) -> tuple[str, ...]:
        """Paths from a patch, from each entry of a multiedit, or from the path field."""
        data = event.payload.get("input")
        try:
            if event.tool == "multiedit":
                return _multiedit_paths(data)
            if event.tool in ("patch", "apply_patch"):
                return _patch_paths(data)
            return _all_strs(data, _PATH_KEYS)
        except UnsafePathError as error:
            diagnostic = _GuardDiagnostic if isinstance(error, _PathDiagnostic) else Blocked
            raise diagnostic(f"unsafe patch target. {error}", message_id="guard.unsafe_target", details={"recovery": "patch"}) from error

    def model_names(self, event: Event) -> tuple[str, ...]:
        """`provider/model` first, then the model's own name."""
        model = event.payload.get("model")
        if isinstance(model, str):
            return (model.strip(),) if model.strip() else ()
        if not isinstance(model, dict):
            return ()
        provider = model.get("providerID", model.get("provider"))
        model_id = model.get("id") or model.get("modelID")
        if not isinstance(model_id, str) or not model_id.strip():
            return ()
        if provider is not None and not (isinstance(provider, str) and provider.strip()):
            return ()
        name = model_id.strip()
        if provider is not None:
            full = f"{provider.strip()}/{name}"
            return (full,) if "/" in name else (full, name)
        return (name,)

    def allow(self, event: Event) -> Reply:
        """The plugin needs a clear yes, and OpenCode still asks its own questions."""
        return Reply({"decision": "allow"})

    def deny(self, event: Event, reason: str) -> Reply:
        """The plugin turns this into an error, which stops the tool."""
        return Reply({"decision": "deny", "reason": reason})

    def add_note(self, event: Event, note: str) -> Reply:
        """The plugin adds this to the system text of the chat."""
        return Reply({"context": note})

    def find_problem(self, root: Path) -> dict[str, str] | None:
        """OpenCode's settings can switch the plugin off, and another plugin can take its name."""
        found = find_disabled_plugin(root)
        return None if found is None else self.broken(*found)
