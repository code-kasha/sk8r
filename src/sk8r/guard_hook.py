"""The Claude Code, Codex and Antigravity hooks for sk8r-guard."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from time import time

from sk8r import context, context_cache
from sk8r.guard import Guard, GuardError, Project, Write, key, locations, read_store, write_store
from sk8r.guard_shell import Found, read_command
from sk8r.safewrite import locked, read_regular, replace_file

HOOK_COMMAND = "sk8r-guard-hook"
TOOLS = ("claude", "codex", "agy")
FILE_TOOLS = {
    "Write": "file_path",
    "Edit": "file_path",
    "MultiEdit": "file_path",
    "NotebookEdit": "notebook_path",
    "write_file": "Path",
    "edit_file": "Path",
    "write_to_file": "TargetFile",
    "replace_file_content": "TargetFile",
    "multi_replace_file_content": "TargetFile",
}
SHELL_TOOLS = ("Bash", "PowerShell", "Monitor", "run_command")
WARNING = "sk8r-guard could not check this command. It can go ahead."
_INPUT_BYTES = 64 * 1024 * 1024
_CHAT_LIFETIME = 30 * 24 * 60 * 60
_PATCH_LINE = re.compile(r"^\*\*\* (Add File|Update File|Delete File|Move to): (.+?)\s*$", re.MULTILINE)


def patch_writes(patch: str, cwd: Path) -> list[Write]:
    """The files a patch names, including the source of a move."""
    writes: list[Write] = []
    for action, name in _PATCH_LINE.findall(patch):
        if action == "Move to" and writes:
            writes.append(Write(writes[-1].path, "delete"))
        writes.append(Write(cwd / name, "delete" if action == "Delete File" else "write"))
    return writes


def _tool_call(tool: str, event: context.Record) -> tuple[str, context.Record]:
    if tool == "agy":
        call = context.table(event.get("toolCall"))
        return context.string(call.get("name")) or "", context.table(call.get("args"))
    return context.string(event.get("tool_name")) or "", context.table(event.get("tool_input"))


def _command(tool_input: context.Record) -> str:
    value = tool_input.get("command")
    if value is None:
        value = tool_input.get("CommandLine")
    if isinstance(value, list) and value and all(isinstance(part, str) for part in value):
        return value[-1] if len(value) > 2 else " ".join(value)
    if not isinstance(value, str):
        raise GuardError("The hook cannot read the command.")
    return value


def intended(tool: str, event: context.Record, cwd: Path) -> Found:
    """Find explicit targets and standalone passes in the tool call."""
    name, tool_input = _tool_call(tool, event)
    if name in SHELL_TOOLS:
        command = _command(tool_input)
        powershell = name == "PowerShell" or (tool in ("codex", "agy") and sys.platform == "win32")
        if re.match(r"^\s*apply_patch\b", command) and "*** Begin Patch" in command:
            return Found(patch_writes(command, cwd))
        return read_command(command, cwd, powershell=powershell)
    if name == "apply_patch":
        writes = patch_writes(_command(tool_input), cwd)
        if not writes:
            raise GuardError("The hook cannot read the patch.")
        return Found(writes)
    if name in FILE_TOOLS:
        path = context.string(tool_input.get(FILE_TOOLS[name]))
        if not path:
            raise GuardError("The hook cannot read the file name.")
        return Found([Write(cwd / path)])
    return Found()


def _clean_chats(directory: Path) -> None:
    """Drop chat records idle for a month, scanning at most once a day."""
    stamp = directory / "cleaned"
    now = time()
    if stamp.exists() and now - stamp.stat().st_mtime < 86400:
        return
    for path in directory.glob("*.json"):
        if now - path.stat().st_mtime > _CHAT_LIFETIME:
            path.unlink()
    stamp.touch()


def _save_chat(path: Path, raw: bytes | None, state: context.Record) -> bytes:
    new = json.dumps(state).encode("utf-8")
    if new != raw:
        replace_file(path, raw, new)
    else:
        os.utime(path, None)
    return new


def _resolve_writes(found: Found) -> list[Write]:
    writes: list[Write] = []
    for write in found.writes:
        try:
            paths = locations(write.path, write.kind)
        except GuardError:
            if not found.shell_paths:
                raise
            continue
        writes.extend(Write(path, write.kind) for path in paths)
    return writes


def _observe(guard: Guard, cwd: Path, found: Found, *, after: bool) -> list[str]:
    places = {cwd, *(write.path for write in found.writes)}
    enrollments: set[Path] = set()
    for folder in found.enrollments:
        folder = folder.resolve()
        if not folder.is_relative_to(guard.temp):
            root = next((path for path in (folder, *folder.parents) if (path / ".git").exists()), folder)
            enrollments.add(root)
    projects = {project for place in places | enrollments if (project := guard.project(place))}
    if not after:
        roots = {project.root for project in projects}
        projects.update(Project(root, root, root.name) for root in enrollments - roots)
    changed = [
        name
        for project in sorted(projects, key=lambda item: item.root)
        for name in guard.observe(
            project, after=after, enrolling=project.root in enrollments and not after, checkout=found.checkout
        )
    ]
    return list(dict.fromkeys(changed))


def _event(tool: str, event: context.Record) -> context.Record | None:
    kind = event.get("hookEventName") if tool == "agy" else event.get("hook_event_name")
    if kind not in ("PreToolUse", "PostToolUse"):
        return None
    session = context.string(event.get("conversationId") if tool == "agy" else event.get("session_id"))
    cwd = Path(context.string(event.get("cwd")) or "")
    if not session or not session.strip() or not cwd.is_absolute() or not cwd.is_dir():
        raise GuardError("The hook cannot identify the chat or its folder.")
    cwd = cwd.resolve()
    directory = context_cache.state_directory() / "guard-chats"
    directory.mkdir(parents=True, exist_ok=True)
    chat = directory / (hashlib.sha256(f"{tool}:{session}".encode()).hexdigest() + ".json")
    # The same lock serializes first events and updates to the shared rule history.
    with locked(directory, wait=2):
        _clean_chats(directory)
        raw = read_regular(chat)
        state = json.loads(raw) if raw is not None else {"cwd": str(cwd), "passes": []}
        raw = _save_chat(chat, raw, state)

        name, _ = _tool_call(tool, event)
        shell = name in SHELL_TOOLS
        after = kind == "PostToolUse"
        if after and not shell:
            return None
        found = intended(tool, event, cwd)
        writes = _resolve_writes(found)
        store_raw, store = read_store()
        guard = Guard(store["projects"])
        passes: set[str] = set(state["passes"])
        reason = None if after else guard.check(Path(state["cwd"]), passes, writes)
        if reason:
            reason = f"sk8r-guard stopped this. {reason}"
            if tool == "agy":
                return {"decision": "deny", "reason": reason}
            return {
                "systemMessage": reason,
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                },
            }
        if not after and found.passes and not found.writes:
            for target in found.passes:
                if isinstance(target, str):
                    passes.add(target)
                else:
                    folder = target.resolve()
                    if (project := guard.project(folder)) and project.root == folder:
                        passes.add(key(project.main))
            state["passes"] = sorted(passes)
            _save_chat(chat, raw, state)
        found.writes = writes
        changed = _observe(guard, cwd, found, after=after)
        if guard.history_changed:
            write_store(store_raw, store)
        if changed:
            if tool == "agy":
                return None
            files = ", ".join(changed)
            return {"systemMessage": f"{files} changed during this command. To undo: `sk8r guard restore`."}
    return None


def respond(tool: str, event: context.Record) -> context.Record | None:
    """Answer one event, letting it proceed if the check fails."""
    try:
        return _event(tool, event)
    except Exception:  # noqa: BLE001 - a hook failure must leave the tool call free to proceed.
        return None if tool == "agy" else {"systemMessage": WARNING}


def command(args: list[str]) -> int:
    """Read an event on stdin and emit only fields the host tool supports."""
    tool = args[0] if len(args) == 1 and args[0] in TOOLS else None
    try:
        raw = sys.stdin.buffer.read(_INPUT_BYTES + 1)
        if tool is None or len(raw) > _INPUT_BYTES:
            raise GuardError("The hook cannot read this event.")
        event = json.loads(raw.decode("utf-8"))
        if not isinstance(event, dict):
            raise GuardError("The event must be an object.")
        answer = respond(tool, event)
    except (GuardError, OSError, ValueError, RecursionError):
        answer = None if tool == "agy" else {"systemMessage": WARNING}
    if answer is None and tool == "agy":
        answer = {}
    if answer is not None:
        try:
            print(json.dumps(answer))
        except OSError:
            print(WARNING, file=sys.stderr)
    return 0


def main() -> int:
    """Run the hook without importing the CLI."""
    return command(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
