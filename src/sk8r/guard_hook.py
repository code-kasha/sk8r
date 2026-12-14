"""The hook that Claude Code and Codex run before and after an AI changes files.

Unlike the context hooks, this one fails closed: when it can't read the event or decide, the write is refused. It never
prints file contents or chat text.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from time import monotonic
from typing import Any

from sk8r import context
from sk8r.guard import Guard, GuardError, Project, Verdict, Write, describe_problems, locations
from sk8r.guard_shell import Found, read_command

HOOK_COMMAND = "sk8r-guard-hook"
TOOLS = ("claude", "codex")
FILE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
SHELL_TOOLS = ("Bash", "PowerShell", "Monitor")
_INPUT_BYTES = 64 * 1024 * 1024  # a whole file can be in the event
_TRANSCRIPT_BYTES = 8 * 1024 * 1024
_READ_SECONDS = 5
_PATCH_LINE = re.compile(r"^\*\*\* (Add File|Update File|Delete File|Move to): (.+?)\s*$", re.MULTILINE)


def patch_writes(patch: str, cwd: Path) -> list[Write]:
    """The files an ``apply_patch`` patch names; the source of a move counts as deleted."""
    writes: list[Write] = []
    for action, name in _PATCH_LINE.findall(patch):
        path = Path(name) if Path(name).is_absolute() else cwd / name
        if action == "Move to" and writes:
            writes.append(Write(writes[-1].path, "delete"))
        writes.append(Write(path, "delete" if action == "Delete File" else "write"))
    return writes


def claude_model(event: context.Record) -> str | None:
    """The model of the chat, or of the subagent, that asked for the tool; Claude's event doesn't name it."""
    value = context.string(event.get("transcript_path"))
    if value is None:
        return None
    path = Path(value)
    agent = context.string(event.get("agent_id"))
    if agent is not None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", agent):
            return None
        path = path.with_suffix("") / "subagents" / f"agent-{agent}.jsonl"
    model = None
    try:
        for item in context.read_tail(path, _TRANSCRIPT_BYTES, monotonic() + _READ_SECONDS, (b'"assistant"',)):
            if item.get("type") != "assistant" or (agent is None and item.get("isSidechain")):
                continue
            name = context.string(context.table(item.get("message")).get("model"))
            if name and name != "<synthetic>":
                model = name
    except OSError:
        return None
    return model


def _command(tool_input: context.Record) -> str:
    value = tool_input.get("command")
    if isinstance(value, list) and value and all(isinstance(part, str) for part in value):
        return value[-1] if len(value) > 2 else " ".join(value)
    if not isinstance(value, str):
        raise GuardError("The guard can't read this command.")
    return value


def _shell(tool: str, name: str, command: str, cwd: Path) -> Found:
    # Codex runs its commands in PowerShell on Windows.
    powershell = name == "PowerShell" or (tool == "codex" and sys.platform == "win32")
    found = read_command(command, cwd, powershell=powershell)
    if "*** Begin Patch" in command:
        found.writes += patch_writes(command, cwd)
        found.read_only = False
    return found


def intended(tool: str, event: context.Record) -> tuple[list[Write], str | None]:
    """The writes a tool call asks for, and an owner-only guard action named in a command."""
    cwd = Path(context.string(event.get("cwd")) or "")
    if not cwd.is_absolute():
        raise GuardError("The guard can't tell which folder this is.")
    name = context.string(event.get("tool_name")) or ""
    tool_input = context.table(event.get("tool_input"))
    if name in SHELL_TOOLS:
        found = _shell(tool, name, _command(tool_input), cwd)
        return ([] if found.read_only else found.writes), found.owner_action
    if name == "apply_patch" or (tool == "codex" and name in FILE_TOOLS):
        writes = patch_writes(_command(tool_input), cwd)
        if not writes:
            raise GuardError("The guard can't read which files this patch changes.")
        return writes, None
    if name in FILE_TOOLS:
        path = context.string(tool_input.get(FILE_TOOLS[name]))
        if path is None:
            raise GuardError("The guard can't tell which file this changes.")
        return [Write(cwd / path)], None
    return [], None


def before(tool: str, event: context.Record) -> Verdict:
    """Decide one tool call before it runs."""
    writes, owner_action = intended(tool, event)
    if owner_action:
        return Verdict(
            False,
            "owner-only",
            f"`sk8r guard {owner_action}` is the owner's command. Ask them to run it in a terminal.",
        )
    if not writes:
        return Verdict(True)
    agent = context.string(event.get("model")) if tool == "codex" else claude_model(event)
    return Guard().check(agent, writes)


def after(tool: str, event: context.Record) -> str | None:
    """What a finished command did to the policy files of the projects it worked in."""
    if event.get("tool_name") not in SHELL_TOOLS:
        return None
    writes, _ = intended(tool, event)
    guard = Guard()
    seen: dict[Path, Project] = {}
    for write in writes:
        for place in locations(write.path, write.kind):
            if project := guard.project(place):
                seen[project.root] = project
    reports = []
    for project in seen.values():
        problems, _ = guard.policy(project)
        if problems:
            reports.append(f"{project.name}: {describe_problems(project, problems)}")
    return "\n".join(reports) or None


def respond(tool: str, event: context.Record) -> dict[str, Any] | None:
    """The hook's answer to one event; ``None`` lets it go ahead."""
    kind = event.get("hook_event_name")
    if kind == "PreToolUse":
        verdict = before(tool, event)
        if verdict.allowed:
            return None
        return {
            "systemMessage": f"sk8r-guard stopped a write. {verdict.message}",
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": f"sk8r-guard [{verdict.code}]: {verdict.message} "
                "Don't work around this; tell the user.",
            },
        }
    if kind == "PostToolUse" and (report := after(tool, event)):
        message = f"sk8r-guard: after this command, a project's agreement isn't the approved one. {report}"
        return {"systemMessage": message, "decision": "block", "reason": message}
    return None


def command(args: list[str]) -> int:
    """Answer one event. Exit 2 refuses the write, for when no answer could be made."""
    try:
        if len(args) != 1 or args[0] not in TOOLS:
            raise GuardError("The hook is set up for an unknown tool.")
        raw = sys.stdin.buffer.read(_INPUT_BYTES + 1)
        if len(raw) > _INPUT_BYTES:
            raise GuardError("The event is too large to check.")
        event = json.loads(raw.decode("utf-8"))
        if not isinstance(event, dict):
            raise GuardError("The event can't be read.")
        answer = respond(args[0], event)
        if answer is not None:
            os.write(sys.stdout.fileno(), (json.dumps(answer) + "\n").encode())
    except Exception as exc:  # noqa: BLE001 - whatever went wrong, the write must not go ahead unchecked.
        detail = str(exc) if isinstance(exc, GuardError) else f"The check failed ({type(exc).__name__})."
        print(f"sk8r-guard [guard-error]: {detail} The write was stopped; tell the user.", file=sys.stderr)
        return 2
    return 0


def main() -> int:
    """Run the hook without importing the CLI."""
    return command(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
