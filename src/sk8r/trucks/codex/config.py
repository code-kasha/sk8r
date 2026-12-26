"""
Written by: GPT-6.2 Sol, Claude Opus 5.6, Gemini 4 Neon
Reviewed by: Gemini Helium (High), Grok 4.5, GPT-6.3 Astra
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

from typing import Any

from sk8r.core.errors import SetupError
from sk8r.trucks.shared.hook_settings import merge_hook_groups, own_groups, parse_json_file

HOOKS_PATH = ".codex/hooks.json"
CONFIG_PATH = ".codex/config.toml"
SKILL_PATH = ".agents/skills/sk8r-codex/SKILL.md"
HOOK_COMMAND = "sk8r-codex-hook"
PATCH_MATCHER = "^apply_patch$"
SHELL_MATCHER = "^Bash$"
SKILL_CONTENT = b"""---
name: sk8r-codex
description: Use when picking up, recording or handing off work in a project configured with sk8r, or when a patch or command was denied by the sk8r guard.
---

# sk8r workflow

- Start with `sk8r status` and `sk8r handoff list`. Read the relevant handoff with
  `sk8r handoff read <id>` and confirm its next action against the workspace.
- Before editing, follow the repository agreement. If a patch or command is denied,
  stop and take the guard's next step with the project owner or ask the user to run it.
- If sk8r reports that project rule files changed after a command, tell the user right away.
- Record the decision and next action with
  `sk8r handoff write --from <actor> --summary "<summary>" --next "<step>"`.
- Use `sk8r --ext codex doctor` to check setup, and `sk8r undo preview` for
  writes recorded by sk8r.
"""

HOOK_TIMEOUT_SECONDS = 15
_KNOWN_SESSION_MATCHERS = (
    "^(startup|resume|clear|compact|fork)$",
    "^(startup|resume|clear|fork)$",
)


def _known_session_groups() -> tuple[list[dict[str, Any]], ...]:
    handler = {"type": "command", "command": HOOK_COMMAND, "timeout": HOOK_TIMEOUT_SECONDS}
    return tuple([{"matcher": matcher, "hooks": [dict(handler)]}] for matcher in _KNOWN_SESSION_MATCHERS)


def expected_groups() -> dict[str, list[dict[str, Any]]]:
    handler = {"type": "command", "command": HOOK_COMMAND, "timeout": HOOK_TIMEOUT_SECONDS}
    return {
        "PreToolUse": [
            {"matcher": PATCH_MATCHER, "hooks": [dict(handler)]},
            {"matcher": SHELL_MATCHER, "hooks": [dict(handler)]},
        ],
        "PostToolUse": [
            {"matcher": SHELL_MATCHER, "hooks": [{**handler, "async": True}]},
        ],
        "SessionStart": [
            {"matcher": "^(startup|resume|clear|compact|fork)$", "hooks": [dict(handler)]},
        ],
    }


def merge_hooks(existing: bytes | None) -> bytes:
    merged = merge_hook_groups(existing, expected_groups(), HOOK_COMMAND, HOOKS_PATH)
    _check_handler_types(merged)
    return merged


def _check_handler_types(raw: bytes) -> None:
    hooks = parse_json_file(raw, HOOKS_PATH).get("hooks", {})
    for event, groups in hooks.items():
        for group in groups:
            for handler in group["hooks"]:
                if not isinstance(handler.get("async", False), bool):
                    raise SetupError(f"{HOOKS_PATH}: {event} async must be true or false.")
                timeout = handler.get("timeout", HOOK_TIMEOUT_SECONDS)
                if type(timeout) is not int or not 0 <= timeout < 2**64:
                    raise SetupError(f"{HOOKS_PATH}: {event} timeout must be an unsigned integer.")


def _handler_works(handler: dict[str, Any], *, allow_async: bool = False) -> bool:
    timeout = handler.get("timeout", HOOK_TIMEOUT_SECONDS)
    has_time = isinstance(timeout, int) and not isinstance(timeout, bool) and timeout > 0
    is_ours = handler.get("command") == HOOK_COMMAND
    allowed_keys = {"type", "command", "timeout", *({"async"} if allow_async else ())}
    async_ok = not allow_async or isinstance(handler.get("async", False), bool)
    return is_ours and has_time and async_ok and handler.keys() <= allowed_keys


def _valid_group(group: dict[str, Any], matchers: tuple[str, ...], *, allow_async: bool = False) -> bool:
    if group.keys() != {"matcher", "hooks"} or group["matcher"] not in matchers:
        return False
    return bool(group["hooks"]) and all(_handler_works(h, allow_async=allow_async) for h in group["hooks"])


def hooks_state(existing: bytes | None) -> str:
    owned = own_groups(existing, HOOK_COMMAND, HOOKS_PATH)
    if existing is not None:
        try:
            _check_handler_types(existing)
        except SetupError:
            return "changed"
    if not owned:
        return "missing"
    if owned == expected_groups():
        return "ready"
    if not owned.keys() <= {"PreToolUse", "PostToolUse", "SessionStart"}:
        return "changed"
    pre = owned.get("PreToolUse", [])
    post = owned.get("PostToolUse", [])
    session = owned.get("SessionStart")
    has_patch = any(group.get("matcher") == PATCH_MATCHER for group in pre)
    pre_ok = bool(pre) and has_patch and all(_valid_group(g, (PATCH_MATCHER, SHELL_MATCHER)) for g in pre)
    post_ok = all(_valid_group(g, (SHELL_MATCHER,), allow_async=True) for g in post)
    session_ok = session in _known_session_groups()
    return "outdated" if pre_ok and post_ok and session_ok else "changed"
