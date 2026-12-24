"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon
Reviewed by: Gemini Helium (Medium), GPT-6.3 Astra, Claude Opus 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

from sk8r.core.connection.models import (
    EXTENSION_API_VERSION,
    CheckSpec,
    CommandSpec,
    Extension,
    GuideTopic,
)
from sk8r.core.setup.models import SetupStep
from sk8r.trucks.opencode.config import HOOK_COMMAND, PLUGIN_PATH, SKILL_PATH, WRITE_TOOLS
from sk8r.trucks.opencode.setup import check_opencode_setup, plan_opencode_setup


def _opencode_info(_args: tuple[str, ...]) -> dict[str, object]:
    return {
        "truck": "opencode",
        "files": [PLUGIN_PATH, SKILL_PATH],
        "hook_command": HOOK_COMMAND,
        "hooks": ["session.context", "session.compaction", "tool.execute.before"],
        "write_tools": list(WRITE_TOOLS),
    }


def build_opencode_extension() -> Extension:
    return Extension(
        name="opencode",
        version="0.1.0",
        api_version=EXTENSION_API_VERSION,
        commands=(CommandSpec("opencode-info", "Show OpenCode plugin and skill paths", _opencode_info),),
        checks=(CheckSpec("opencode.plugin", "OpenCode sk8r setup", check_opencode_setup),),
        setup_steps=(
            SetupStep("opencode.plugin", "opencode", "Install OpenCode plugin and skill", plan_opencode_setup),
        ),
        guide_topic=GuideTopic(
            "opencode",
            "OpenCode truck",
            "Project plugin and workflow skill for OpenCode v2.",
            f"Preview with `sk8r --ext opencode setup plan --mode project`. Setup writes "
            f"`{PLUGIN_PATH}` and `{SKILL_PATH}` without modifying `opencode.json`. Check the "
            "result with `sk8r --ext opencode doctor`.",
        ),
    )
