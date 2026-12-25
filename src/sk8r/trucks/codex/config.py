"""
Written by: GPT-6.2 Sol, Claude Opus 5.6
Reviewed by: Gemini Helium (High), Grok 4.5
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

from typing import Any

from sk8r.trucks.shared.hook_settings import merge_hook_groups, own_groups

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

HOOK_TIMEOUT_SECONDS = 15


def expected_groups() -> dict[str, list[dict[str, Any]]]:
    handler = {"type": "command", "command": HOOK_COMMAND, "timeout": HOOK_TIMEOUT_SECONDS}
    matchers = {"PreToolUse": PATCH_MATCHER, "SessionStart": "^(startup|resume|clear|compact|fork)$"}
    return {event: [{"matcher": matcher, "hooks": [handler]}] for event, matcher in matchers.items()}


def merge_hooks(existing: bytes | None) -> bytes:
    return merge_hook_groups(existing, expected_groups(), HOOK_COMMAND, HOOKS_PATH)


def _still_checks_edits(group: dict[str, Any]) -> bool:
    if group.keys() != {"matcher", "hooks"} or group["matcher"] != PATCH_MATCHER:
        return False
    return all(_handler_works(handler) for handler in group["hooks"])


def _handler_works(handler: dict[str, Any]) -> bool:
    timeout = handler.get("timeout", HOOK_TIMEOUT_SECONDS)
    has_time = isinstance(timeout, int) and not isinstance(timeout, bool) and timeout > 0
    is_ours = handler.get("command") == HOOK_COMMAND
    return is_ours and has_time and handler.keys() <= {"type", "command", "timeout"}


def hooks_state(existing: bytes | None) -> str:
    owned = own_groups(existing, HOOK_COMMAND, HOOKS_PATH)
    if not owned:
        return "missing"
    if owned == expected_groups():
        return "ready"
    groups = owned.get("PreToolUse", [])
    return "outdated" if groups and all(map(_still_checks_edits, groups)) else "changed"
