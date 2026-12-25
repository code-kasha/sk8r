"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from sk8r.core.errors import UnsafePathError
from sk8r.trucks.opencode.config import (
    PLUGIN_CONTENT,
    PLUGIN_PATH,
    SKILL_CONTENT,
    SKILL_PATH,
    WRITE_TOOLS,
)
from sk8r.trucks.opencode.doctor import find_disabled_plugin
from sk8r.trucks.shared.edit_guard import EditGuard
from sk8r.trucks.shared.events import Blocked, Event, Moment, Reply, find_moment
from sk8r.trucks.shared.installed_files import HookFile, SkillFile
from sk8r.trucks.shared.patches import extract_patch_paths
from sk8r.trucks.shared.project_files import ProjectFiles
from sk8r.trucks.shared.session_notes import SessionNotes

_PATH_KEYS = ("path", "filePath", "file_path")
_PATCH_KEYS = ("patchText", "patch", "command", "input")
_MOMENTS = {"tool.execute.before": Moment.BEFORE_TOOL, "session.context": Moment.CHAT_START}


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


class OpenCodeTruck(EditGuard, SessionNotes, ProjectFiles):
    """OpenCode v2. A small plugin passes every tool call to the hook, and blocks if it can't."""

    name = "opencode"
    title = "OpenCode"
    blocks_without_hook = True
    sees_every_tool = True
    max_input_bytes = 1024 * 1024
    failure_note = "the write check failed, so this write is blocked ({kind}: {detail})."
    edit_tools = WRITE_TOOLS
    accepts_relative_paths = True
    stays_in_project = False
    missing_model = (
        "OpenCode did not report the active model.",
        "Start a fresh session or confirm the sk8r OpenCode plugin is up to date.",
    )
    setup_id = "plugin"
    files = (
        HookFile(PLUGIN_PATH, PLUGIN_CONTENT, "Write the sk8r write-guard and session-context plugin"),
        SkillFile(SKILL_PATH, SKILL_CONTENT),
    )
    info: ClassVar[dict[str, object]] = {
        "hooks": ["session.context", "session.compaction", "tool.execute.before"],
        "write_tools": list(WRITE_TOOLS),
    }

    def read_event(self, payload: dict[str, Any]) -> Event:
        """The plugin's own format. The project folder is the worktree, if OpenCode has one."""
        moment = find_moment(_MOMENTS, payload.get("event"))
        cwd, tool = payload.get("cwd"), payload.get("tool")
        folder = cwd if moment is Moment.CHAT_START else payload.get("worktree") or cwd
        return Event(
            moment,
            payload,
            tool=tool.lower() if isinstance(tool, str) else "",
            folder=folder if isinstance(folder, str) else "",
            cwd=Path(cwd) if isinstance(cwd, str) and cwd.strip() else None,
            edits_files=payload.get("permission") == "edit",
        )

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
            raise Blocked(f"unsafe patch target. {error}") from error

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
