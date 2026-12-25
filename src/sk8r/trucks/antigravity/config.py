"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Claude Opus 5.5, Gemini Carbon (High)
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
HOOK_TIMEOUT_SECONDS = 15

SKILL_MARKDOWN = """---
name: sk8r
description: >-
  Use when working in a repository configured with sk8r to check workspace status,
  verify agreement and write-guard rules, manage session handoffs, inspect project
  health, or preview and restore safe undo history.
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
   `sk8r doctor`
   `sk8r undo preview`

Never bypass `sk8r.toml`, `AGENTS.md`, or `never_create` rules. If a write is
denied by the guard, send a read-only proposal to the project lead(s) named in
the guard message.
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
    payload = {
        PLUGIN_NAME: {
            "PreToolUse": [
                {
                    "matcher": WRITE_TOOL_MATCHER,
                    "hooks": [
                        {
                            "type": "command",
                            "command": HOOK_COMMAND,
                            "timeout": HOOK_TIMEOUT_SECONDS,
                        }
                    ],
                }
            ],
            "SessionStart": [
                {
                    "type": "command",
                    "command": HOOK_COMMAND,
                    "timeout": HOOK_TIMEOUT_SECONDS,
                }
            ],
        }
    }
    return json.dumps(payload, indent=2) + "\n"


def render_skill_markdown() -> str:
    return SKILL_MARKDOWN


def expected_plugin_files() -> tuple[tuple[str, bytes, str], ...]:
    return (
        (
            PLUGIN_MANIFEST_REL,
            render_plugin_manifest().encode("utf-8"),
            "Write Antigravity sk8r plugin manifest",
        ),
        (
            PLUGIN_HOOKS_REL,
            render_hooks_config().encode("utf-8"),
            "Write Antigravity sk8r lifecycle hooks",
        ),
        (
            PLUGIN_SKILL_REL,
            render_skill_markdown().encode("utf-8"),
            "Write Antigravity sk8r workflow skill",
        ),
    )
