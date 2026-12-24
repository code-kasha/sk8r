"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/claude.md
"""

from __future__ import annotations

import json
import os
import re
from decimal import Decimal
from typing import Any

from sk8r.core.errors import SetupError

SETTINGS_PATH = ".claude/settings.json"
LOCAL_SETTINGS_PATH = ".claude/settings.local.json"
SKILL_DIR = ".claude/skills/sk8r"
SKILL_PATH = f"{SKILL_DIR}/SKILL.md"
MANAGED_FILES = (SETTINGS_PATH, LOCAL_SETTINGS_PATH, SKILL_PATH)
HOOK_COMMAND = "sk8r-claude-hook"
WRITE_TOOL_MATCHER = "Write|Edit|NotebookEdit"
SHELL_TOOL_MATCHER = "Bash|PowerShell"
BASH_COMMAND_FILTERS = (
    "Bash(rm *)",
    "Bash(*/rm *)",
    "Bash(mv *)",
    "Bash(*/mv *)",
    "Bash(rmdir *)",
    "Bash(unlink *)",
    "Bash(shred *)",
    "Bash(cmd *)",
    "Bash(bash -*c *)",
    "Bash(sh -*c *)",
    "Bash(eval *)",
    "Bash(pwsh *)",
    "Bash(powershell *)",
    "Bash(find *-delete*)",
    "Bash(find *-exec*)",
)
POWERSHELL_COMMAND_FILTERS = (
    "PowerShell(Remove-Item *)",
    "PowerShell(Move-Item *)",
    "PowerShell(Rename-Item *)",
    "PowerShell(Invoke-Expression *)",
    "PowerShell(pwsh *)",
    "PowerShell(powershell *)",
    "PowerShell(cmd *)",
)
GUARD_PROMISE_LINES = (
    (
        "What the guard does: It checks file edits before they happen. It stops the usual commands "
        "that would delete or move your project or its Git history. If another command changes your "
        "project's rules, your AI is told to let you know."
    ),
    (
        "What stays your responsibility: The guard can be bypassed. A script or an unusual command "
        "can still change or delete your files, and the guard may not notice. Watch what your AI "
        "runs, and keep a backup outside the project. It's a helmet, not a wall."
    ),
)
HOOK_TIMEOUT_SECONDS = 15
SKILL_CONTENT = b"""---
name: sk8r
description: Use when picking up, recording or handing off work in a project configured with sk8r, or when a file edit or command was denied by the sk8r guard.
---

# sk8r workflow

- Start with `sk8r status` and `sk8r handoff list`. Read the relevant handoff with
  `sk8r handoff read <id>` and confirm its next action against the workspace.
- If the guard denies an edit or command, stop. Send a read-only proposal to the project lead
  named in the message, or ask the user to run the command. Do not bypass the guard.
- If sk8r reports that project rule files changed after a command, tell the user right away.
- Record the decision and next action with
  `sk8r handoff write --from <actor> --summary "<summary>" --next "<step>"`.
- Use `sk8r --ext claude doctor` to check setup, and `sk8r undo preview` for
  writes recorded by sk8r.
"""

_HOOK_NAMES = (HOOK_COMMAND, f"{HOOK_COMMAND}.exe")
_PLAIN_COMMAND_RE = re.compile(r"[\w.:\\/~-]+")
_INDENT_RE = re.compile(r"^\{\r?\n([ \t]+)\S")


def _base_handler() -> dict[str, Any]:
    return {
        "type": "command",
        "command": HOOK_COMMAND,
        "args": [],
        "timeout": HOOK_TIMEOUT_SECONDS,
    }


def expected_groups() -> dict[str, list[dict[str, Any]]]:
    handler = _base_handler()
    post_group = {
        "matcher": SHELL_TOOL_MATCHER,
        "hooks": [{**handler, "asyncRewake": True}],
    }
    return {
        "PreToolUse": [
            {
                "matcher": WRITE_TOOL_MATCHER,
                "hooks": [{**handler, "onFailure": "block"}],
            },
            {
                "matcher": "Bash",
                "hooks": [{**handler, "if": pattern, "onFailure": "block"} for pattern in BASH_COMMAND_FILTERS],
            },
            {
                "matcher": "PowerShell",
                "hooks": [
                    {**handler, "if": pattern, "onFailure": "block"} for pattern in POWERSHELL_COMMAND_FILTERS
                ],
            },
        ],
        "PostToolUse": [dict(post_group)],
        "PostToolUseFailure": [dict(post_group)],
        "SessionStart": [{"hooks": [dict(handler)]}],
    }


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("it repeats a key")
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"{value} is not a JSON value")


def _exact_float(value: str) -> float:
    number = float(value)
    if Decimal(repr(number)) != Decimal(value):
        raise ValueError(f"the number {value} can't be rewritten exactly")
    return number


def parse_settings(raw: bytes, source: str = SETTINGS_PATH) -> dict[str, Any]:
    try:
        document = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            parse_float=_exact_float,
        )
    except (ValueError, ArithmeticError, RecursionError) as exc:
        raise SetupError(f"{source} is not usable JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise SetupError(f"{source} must contain a JSON object.")
    return document


def _is_own_handler(handler: dict[str, Any]) -> bool:
    command = handler.get("command")
    if handler.get("type") != "command" or not isinstance(command, str):
        return False
    if "args" not in handler:
        command = command.strip()
        if len(command) > 1 and command[0] == command[-1] == '"':
            command = command[1:-1]
        elif _PLAIN_COMMAND_RE.fullmatch(command) is None:
            return False
        if any(char in command for char in '"$`;&|<>\n'):
            return False
    name = re.split(r"[\\/]", command)[-1]
    return (name.lower() if os.name == "nt" else name) in _HOOK_NAMES


def _split_groups(event: str, groups: Any) -> tuple[list[Any], list[Any]]:
    if not isinstance(groups, list):
        raise SetupError(f"{SETTINGS_PATH} must contain an array for hooks.{event}.")
    kept: list[Any] = []
    owned: list[Any] = []
    for group in groups:
        handlers = group.get("hooks") if isinstance(group, dict) else None
        if not isinstance(handlers, list) or not all(isinstance(h, dict) for h in handlers):
            raise SetupError(f"{SETTINGS_PATH} contains a malformed hooks.{event} group.")
        others = [handler for handler in handlers if not _is_own_handler(handler)]
        if len(others) == len(handlers):
            kept.append(group)
            continue
        owned.append({**group, "hooks": [h for h in handlers if _is_own_handler(h)]})
        if others:
            kept.append({**group, "hooks": others})
    return kept, owned


def guard_state(settings: bytes | None) -> str:
    hooks = parse_settings(settings).get("hooks", {}) if settings is not None else {}
    if not isinstance(hooks, dict):
        raise SetupError(f"{SETTINGS_PATH} must contain an object for hooks.")
    owned = {event: _split_groups(event, groups)[1] for event, groups in hooks.items()}
    if not any(owned.values()):
        return "missing"
    expected = expected_groups()
    if (
        owned.get("PreToolUse") == expected["PreToolUse"]
        and owned.get("PostToolUse") == expected["PostToolUse"]
        and owned.get("PostToolUseFailure") == expected["PostToolUseFailure"]
        and owned.get("SessionStart") == expected["SessionStart"]
    ):
        return "ready"
    legacy_pre = [expected["PreToolUse"][0]]
    if (
        owned.get("PreToolUse") == legacy_pre
        and not owned.get("PostToolUse")
        and not owned.get("PostToolUseFailure")
    ):
        return "outdated"
    return "weakened"


def _render(document: dict[str, Any], existing: bytes | None) -> bytes:
    source = "" if existing is None else existing.decode("utf-8")
    indent = _INDENT_RE.match(source)
    try:
        text = json.dumps(
            document, ensure_ascii=False, allow_nan=False, indent=indent.group(1) if indent else 2
        )
        rendered = f"{text}\n".encode()
    except (ValueError, RecursionError) as exc:
        raise SetupError(f"{SETTINGS_PATH} can't be rewritten safely: {exc}") from exc
    return rendered.replace(b"\n", b"\r\n") if "\r\n" in source else rendered


def merge_settings(existing: bytes | None) -> bytes:
    document = {} if existing is None else parse_settings(existing)
    hooks = document.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise SetupError(f"{SETTINGS_PATH} must contain an object for hooks.")
    expected = expected_groups()
    changed = False
    for event in list(dict.fromkeys((*hooks, *expected))):
        kept, owned = _split_groups(event, hooks.get(event, []))
        wanted = expected.get(event, [])
        if owned == wanted:
            continue
        changed = True
        if kept or wanted:
            hooks[event] = kept + wanted
        else:
            del hooks[event]
    if existing is not None and not changed:
        return existing
    return _render(document, existing)
