"""
Written by: Claude Opus 5.6
Reviewed by:
Date: 2026-12-23
Docs: src/sk8r/docs/code/trucks/claude.md
"""

from __future__ import annotations

import json
import re
from typing import Any

from sk8r.core.errors import SetupError

SETTINGS_PATH = ".claude/settings.json"
LOCAL_SETTINGS_PATH = ".claude/settings.local.json"
SKILL_DIR = ".claude/skills/sk8r"
SKILL_PATH = f"{SKILL_DIR}/SKILL.md"
HOOK_COMMAND = "sk8r-claude-hook"
WRITE_TOOL_MATCHER = "Write|Edit|NotebookEdit"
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

_OWN_COMMAND_RE = re.compile(rf'(?:^|[\\/"]){re.escape(HOOK_COMMAND)}(?:\.exe)?(?:["\s]|$)')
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
        raise SetupError(f"{SETTINGS_PATH} repeats a key. Remove the duplicate first.")
    return result


def _reject_constant(value: str) -> None:
    raise SetupError(f"{SETTINGS_PATH} contains the invalid JSON value {value}.")


def parse_settings(raw: bytes) -> dict[str, Any]:
    try:
        document = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (ValueError, RecursionError) as exc:
        raise SetupError(f"{SETTINGS_PATH} is not valid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise SetupError(f"{SETTINGS_PATH} must contain a JSON object.")
    return document


def _is_own_handler(handler: dict[str, Any]) -> bool:
    command = handler.get("command")
    return isinstance(command, str) and _OWN_COMMAND_RE.search(command) is not None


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
        owned.append(group)
        if others:
            kept.append({**group, "hooks": others})
    return kept, owned


def _render(document: dict[str, Any], existing: bytes | None) -> bytes:
    source = "" if existing is None else existing.decode("utf-8")
    indent = _INDENT_RE.match(source)
    text = json.dumps(document, ensure_ascii=False, indent=indent.group(1) if indent else 2) + "\n"
    if "\r\n" in source:
        text = text.replace("\n", "\r\n")
    return text.encode("utf-8")


def merge_settings(existing: bytes | None) -> bytes:
    document = {} if existing is None else parse_settings(existing)
    hooks = document.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise SetupError(f"{SETTINGS_PATH} must contain an object for hooks.")
    expected = expected_groups()
    changed = False
    for event in list(dict.fromkeys((*hooks, *expected))):
        kept, owned = _split_groups(event, hooks.get(event, []))
        wanted = [expected[event]] if event in expected else []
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
