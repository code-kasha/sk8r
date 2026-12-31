"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), GPT-6.2 Sol, Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/antigravity.md
"""

from __future__ import annotations

import json

from sk8r.trucks.shared.workflow import render_workflow_skill

PLUGIN_NAME = "sk8r"
PLUGIN_VERSION = "0.8.0"
LEGACY_MANIFEST_HASHES = (
    "2437f5eab83d051fefde772632bb9d2d66ddf421f081448b4b6be7ba5be46567",
    "e79ef3a2c203a2fc34a5ecd88c54cb37c2678ce75161cf473479529800ccfe94",
)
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

SKILL_MARKDOWN: str


def render_plugin_manifest() -> str:
    payload = {
        "name": PLUGIN_NAME,
        "version": PLUGIN_VERSION,
        "author": {"name": "code-kasha", "url": "https://github.com/code-kasha/sk8r"},
        "homepage": "https://github.com/code-kasha/sk8r/tree/main/src/sk8r/docs",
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


def __getattr__(name: str) -> str:
    if name == "SKILL_MARKDOWN":
        return render_workflow_skill("antigravity")
    raise AttributeError(name)
