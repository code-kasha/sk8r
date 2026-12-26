"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (Medium), GPT-6.3 Astra, Claude Opus 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

from sk8r.trucks.opencode.plugin_js import render_plugin

PLUGIN_DIR = ".opencode/plugins"
ALT_PLUGIN_DIR = ".opencode/plugin"
PLUGIN_PATH = f"{PLUGIN_DIR}/sk8r.js"
SKILL_DIR = ".opencode/skills/sk8r"
SKILL_PATH = f"{SKILL_DIR}/SKILL.md"
HOOK_COMMAND = "sk8r-opencode-hook"
HOOK_TIMEOUT_MS = 15000
WRITE_TOOLS = ("write", "edit", "patch", "apply_patch", "multiedit")
SHELL_TOOLS = ("shell", "bash")
LEGACY_PLUGIN_HASHES = (
    "d8e64cc2cfc37b007cb53d4f30beea36c359d4135c3b93b65a60ade5fde6172e",
    "9510d750bcf21d74a6870443671cd14179e79fd415a4d7a70f709090ac4ae3af",
)
CONFIG_FILES = (
    "opencode.json",
    "opencode.jsonc",
    ".opencode/opencode.json",
    ".opencode/opencode.jsonc",
)
PROTECTED_FILES = (
    PLUGIN_PATH,
    SKILL_PATH,
    *CONFIG_FILES,
)
PLUGIN_CONTENT = render_plugin(HOOK_COMMAND, HOOK_TIMEOUT_MS, WRITE_TOOLS, SHELL_TOOLS)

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
- Use `sk8r --ext opencode doctor` to check setup, and `sk8r undo preview` for
  writes recorded by sk8r.
"""
