"""
Written by: GPT-6.2 Sol, Claude Opus 5.6, Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Grok 4.5, GPT-6.3 Astra, Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-31
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

from typing import Any

from sk8r.core.errors import SetupError
from sk8r.trucks.shared.hook_settings import merge_hook_groups, own_groups, parse_json_file
from sk8r.trucks.shared.workflow import render_workflow_skill

HOOKS_PATH = ".codex/hooks.json"
CONFIG_PATH = ".codex/config.toml"
SKILL_PATH = ".agents/skills/sk8r-codex/SKILL.md"
HOOK_COMMAND = "sk8r-codex-hook"
PATCH_MATCHER = "^apply_patch$"
SHELL_MATCHER = "^Bash$"
SKILL_CONTENT: bytes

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
            {"matcher": PATCH_MATCHER, "hooks": [dict(handler, statusMessage="sk8r: checking file edits")]},
            {"matcher": SHELL_MATCHER, "hooks": [dict(handler, statusMessage="sk8r: checking shell commands")]},
        ],
        "PostToolUse": [
            {"matcher": SHELL_MATCHER, "hooks": [{**handler, "async": True, "statusMessage": "sk8r: watching rule files"}]},
        ],
        "SessionStart": [
            {"matcher": _KNOWN_SESSION_MATCHERS[0], "hooks": [dict(handler, statusMessage="sk8r: loading project notes")]},
        ],
    }


def merge_hooks(existing: bytes | None) -> bytes:
    if existing is not None:
        own_groups(existing, HOOK_COMMAND, HOOKS_PATH)
        _check_handler_types(existing)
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
                if handler.get("statusMessage") is not None and not isinstance(handler["statusMessage"], str):
                    raise SetupError(f"{HOOKS_PATH}: {event} statusMessage must be text or null.")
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
    titles = {
        (event, group["matcher"]): group["hooks"][0]["statusMessage"]
        for event, groups in expected_groups().items() for group in groups
    }
    for event, groups in owned.items():
        for group in groups:
            for handler in group["hooks"]:
                if "statusMessage" in handler:
                    matcher = group.get("matcher")
                    expected = titles.get((event, matcher)) if isinstance(matcher, str) else None
                    if not expected or handler.pop("statusMessage") != expected:
                        return "changed"
    pre = owned.get("PreToolUse", [])
    post = owned.get("PostToolUse", [])
    session = owned.get("SessionStart")
    has_patch = any(group.get("matcher") == PATCH_MATCHER for group in pre)
    pre_ok = bool(pre) and has_patch and all(_valid_group(g, (PATCH_MATCHER, SHELL_MATCHER)) for g in pre)
    post_ok = all(_valid_group(g, (SHELL_MATCHER,), allow_async=True) for g in post)
    session_ok = session in _known_session_groups()
    return "outdated" if pre_ok and post_ok and session_ok else "changed"


def __getattr__(name: str) -> bytes:
    if name == "SKILL_CONTENT":
        return render_workflow_skill("codex").encode("utf-8")
    raise AttributeError(name)
