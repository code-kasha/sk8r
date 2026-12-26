"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High), GPT-6.2 Sol
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/antigravity.md
"""

from __future__ import annotations

import json

PLUGIN_NAME = "sk8r"
PLUGIN_REL_DIR = ".agents/plugins/sk8r"
PLUGIN_MANIFEST_REL = ".agents/plugins/sk8r/plugin.json"
PLUGIN_HOOKS_REL = ".agents/plugins/sk8r/hooks.json"
PLUGIN_SKILL_REL = ".agents/plugins/sk8r/skills/sk8r/SKILL.md"
HOOK_COMMAND = "sk8r-antigravity-hook"
WRITE_TOOL_MATCHER = (
    "write_file|edit_file|replace_file_content|multi_replace_file_content|write_to_file"
)
SHELL_TOOL_MATCHER = "run_command"
HOOK_TIMEOUT_SECONDS = 15
OLD_HOOK_COMMAND = "sk8r-agy-hook"
LEGACY_HOOKS_HASHES = (
    "eb9bb43ef46ba12c45076991099b1b3023a6c0bb81c1382f9e3b49b0ade884d3",
    "28cd960758aaadbc6efa99238eaa1aa6a09406a41fc746e5795c7a81ce664ac5",
)

SKILL_MARKDOWN = """---
name: sk8r
description: >-
  Use when working in a repository configured with sk8r to check workspace status,
  verify agreement and guard rules, handle a denied edit or command, manage session
  handoffs, inspect project health, or preview and restore safe undo history.
---

# sk8r Workflow

Use `sk8r` CLI commands for safe, local-first project continuity:

1. Check current Pulse and handoffs before editing:
   `sk8r status`
2. List or read open session handoffs:
   `sk8r handoff list`
   `sk8r handoff read <id>`
3. Verify model and target path permissions before proposing edits:
   `sk8r guard check --model <model> --path <relative-path>`
4. Leave a handoff before ending a session:
   `sk8r handoff write --from <actor> --summary "<summary>" --next "<step>"`
5. Inspect project health or undo history when recovering from mistakes:
   `sk8r --ext antigravity doctor`
   `sk8r undo preview`

Never bypass `sk8r.toml`, `AGENTS.md`, or `never_create` rules. If the guard denies
an edit or command, stop: send a read-only proposal to the project lead(s) named in
the message, or ask the user to run the command. If sk8r reports that project rule
files changed after a command, tell the user right away.
"""


def render_plugin_manifest() -> str:
    payload = {
        "name": PLUGIN_NAME,
        "author": {"name": "code-kasha", "url": "https://github.com/code-kasha/sk8r"},
        "homepage": "https://github.com/code-kasha/sk8r-docs",
        "repository": {"type": "git", "url": "https://github.com/code-kasha/sk8r"},
    }
    return json.dumps(payload, indent=2) + "\n"


def render_hooks_config() -> str:
    handler = {
        "type": "command",
        "command": HOOK_COMMAND,
        "timeout": HOOK_TIMEOUT_SECONDS,
    }
    payload = {
        PLUGIN_NAME: {
            "PreToolUse": [
                {"matcher": WRITE_TOOL_MATCHER, "hooks": [dict(handler)]},
                {"matcher": SHELL_TOOL_MATCHER, "hooks": [dict(handler)]},
            ],
            "PostInvocation": [dict(handler)],
            "SessionStart": [dict(handler)],
        }
    }
    return json.dumps(payload, indent=2) + "\n"
