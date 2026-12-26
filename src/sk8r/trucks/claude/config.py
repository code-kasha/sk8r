"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/claude.md
"""

from __future__ import annotations

from typing import Any

from sk8r.trucks.shared.hook_settings import merge_hook_groups, own_groups, parse_json_file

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


def parse_settings(raw: bytes, source: str = SETTINGS_PATH) -> dict[str, Any]:
    return parse_json_file(raw, source)


def guard_state(settings: bytes | None) -> str:
    owned = own_groups(settings, HOOK_COMMAND, SETTINGS_PATH)
    if not owned:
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


def merge_settings(existing: bytes | None) -> bytes:
    return merge_hook_groups(existing, expected_groups(), HOOK_COMMAND, SETTINGS_PATH)
