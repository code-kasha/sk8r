"""
Written by: GPT-6.2 Sol, Claude Opus 5.6
Reviewed by: pending
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

import json
from typing import Any

from sk8r.core.errors import SetupError

HOOKS_PATH = ".codex/hooks.json"
CONFIG_PATH = ".codex/config.toml"
SKILL_PATH = ".agents/skills/sk8r-codex/SKILL.md"
HOOK_COMMAND = "sk8r-codex-hook"
PATCH_MATCHER = "^apply_patch$"
SKILL_CONTENT = b"""---
name: sk8r-codex
description: Use when picking up or handing off work in a project configured with sk8r.
---

# sk8r workflow

- Start with `sk8r status` and `sk8r handoff list`. Read the relevant handoff with
  `sk8r handoff read <id>` and confirm its next action against the workspace.
- Before editing, follow the repository agreement. If a patch is denied, take
  the guard's next step with the project owner.
- Record the decision and next action with
  `sk8r handoff write --from <actor> --summary "<summary>" --next "<step>"`.
- Use `sk8r --ext codex doctor` to check setup, and `sk8r undo preview` for
  writes recorded by sk8r.
"""

_MATCHERS = {"PreToolUse": PATCH_MATCHER, "SessionStart": "^(startup|resume|clear|fork)$"}


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise SetupError(f"Duplicate key in {HOOKS_PATH}: {key!r}.")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise SetupError(f"Invalid JSON value in {HOOKS_PATH}: {value}.")


def merge_hooks(existing: bytes | None) -> bytes:
    document = {} if existing is None else json.loads(
        existing.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_invalid_constant
    )
    if not isinstance(document, dict) or not isinstance(document.setdefault("hooks", {}), dict):
        raise SetupError(f"{HOOKS_PATH} must contain a JSON object with a hooks object.")
    hooks = document["hooks"]
    changed = False
    for event, matcher in _MATCHERS.items():
        groups = hooks.setdefault(event, [])
        if not isinstance(groups, list):
            raise SetupError(f"{HOOKS_PATH} must contain an array for {event}.")
        expected = {
            "matcher": matcher,
            "hooks": [{"type": "command", "command": HOOK_COMMAND, "timeout": 15}],
        }
        installed = []
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                raise SetupError(f"{HOOKS_PATH} contains a malformed {event} hook group.")
            for handler in group["hooks"]:
                if not isinstance(handler, dict):
                    raise SetupError(f"{HOOKS_PATH} contains a malformed {event} hook handler.")
                if HOOK_COMMAND in (handler.get("command"), handler.get("command_windows")):
                    installed.append(group)
        if installed == [expected] and isinstance(installed[0]["hooks"][0]["timeout"], int):
            continue
        if installed:
            raise SetupError(f"Resolve the conflicting {HOOK_COMMAND} definition in {HOOKS_PATH}.")
        groups.append(expected)
        changed = True
    if not changed and existing is not None:
        return existing
    return (json.dumps(document, ensure_ascii=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def hooks_state(existing: bytes | None) -> str:
    return "ready" if existing is not None and merge_hooks(existing) == existing else "missing"
