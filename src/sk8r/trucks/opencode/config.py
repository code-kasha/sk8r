"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (Medium), GPT-6.3 Astra, Claude Opus 5.6, Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-31
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

from sk8r.trucks.opencode.plugin_js import render_plugin
from sk8r.trucks.shared.workflow import render_workflow_skill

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
    "4b213fde8f560d9b29c3d07c697bd5f485b99d5399895b2fa48020ce9b748fdd",
    "eccd49fd43676a8e19feb8d097df27a7b5e19c2cf855fa81677d5b2270097c13",
    "4d5c2414deb74e8b54de91d8d61d505931204cb3f8899d610bec47b255157c1d",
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

SKILL_CONTENT: bytes


def __getattr__(name: str) -> bytes:
    if name == "SKILL_CONTENT":
        return render_workflow_skill("opencode").encode("utf-8")
    raise AttributeError(name)
