"""
Written by: Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Gemini Helium (High)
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
SHELL_TOOLS = ("Bash", "PowerShell")
AFTER_TOOL_EVENTS = ("PostToolUse", "PostToolUseFailure")
HOOK_TIMEOUT_SECONDS = 15
SKILL_CONTENT = b"""---
name: sk8r
description: Use when picking up, recording or handing off work in a project configured with sk8r, or when a file edit was denied by the sk8r guard.
---

# sk8r workflow

- Start with `sk8r status` and `sk8r handoff list`. Read the relevant handoff with
  `sk8r handoff read <id>` and confirm its next action against the workspace.
- If the guard denies an edit, stop. Send a read-only proposal to the project lead
  named in the message. Do not make the same change through a shell command.
- Record the decision and next action with
  `sk8r handoff write --from <actor> --summary "<summary>" --next "<step>"`.
- Use `sk8r --ext claude doctor` to check setup, and `sk8r undo preview` for
  writes recorded by sk8r.
"""

_HOOK_NAMES = (HOOK_COMMAND, f"{HOOK_COMMAND}.exe")
_PLAIN_COMMAND_RE = re.compile(r"[\w.:\\/~-]+")
_INDENT_RE = re.compile(r"^\{\r?\n([ \t]+)\S")


def expected_groups() -> dict[str, dict[str, Any]]:
    handler = {
        "type": "command",
        "command": HOOK_COMMAND,
        "args": [],
        "timeout": HOOK_TIMEOUT_SECONDS,
    }
    return {
        "PreToolUse": {
            "matcher": WRITE_TOOL_MATCHER,
            "hooks": [{**handler, "onFailure": "block"}],
        },
        "SessionStart": {"hooks": [dict(handler)]},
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


def _is_newer_group(event: str, group: dict[str, Any]) -> bool:
    if event in AFTER_TOOL_EVENTS:
        return True
    matcher = group.get("matcher")
    return event == "PreToolUse" and isinstance(matcher, str) and set(matcher.split("|")) <= set(SHELL_TOOLS)


def _split_groups(event: str, groups: Any) -> tuple[list[Any], list[Any], list[Any]]:
    if not isinstance(groups, list):
        raise SetupError(f"{SETTINGS_PATH} must contain an array for hooks.{event}.")
    kept: list[Any] = []
    owned: list[Any] = []
    newer: list[Any] = []
    for group in groups:
        handlers = group.get("hooks") if isinstance(group, dict) else None
        if not isinstance(handlers, list) or not all(isinstance(h, dict) for h in handlers):
            raise SetupError(f"{SETTINGS_PATH} contains a malformed hooks.{event} group.")
        others = [handler for handler in handlers if not _is_own_handler(handler)]
        if len(others) == len(handlers):
            kept.append(group)
            continue
        own_group = {**group, "hooks": [h for h in handlers if _is_own_handler(h)]}
        (newer if _is_newer_group(event, group) else owned).append(own_group)
        if others:
            kept.append({**group, "hooks": others})
    return kept, owned, newer


def guard_state(settings: bytes | None) -> str:
    hooks = parse_settings(settings).get("hooks", {}) if settings is not None else {}
    if not isinstance(hooks, dict):
        raise SetupError(f"{SETTINGS_PATH} must contain an object for hooks.")
    split = {event: _split_groups(event, groups) for event, groups in hooks.items()}
    if not any(owned or newer for _, owned, newer in split.values()):
        return "missing"
    _, owned, _ = split.get("PreToolUse", ([], [], []))
    return "ready" if owned == [expected_groups()["PreToolUse"]] else "weakened"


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
        kept, owned, newer = _split_groups(event, hooks.get(event, []))
        wanted = [expected[event]] if event in expected else []
        if owned == wanted:
            continue
        changed = True
        if kept or wanted or newer:
            hooks[event] = kept + wanted + newer
        else:
            del hooks[event]
    if existing is not None and not changed:
        return existing
    return _render(document, existing)
