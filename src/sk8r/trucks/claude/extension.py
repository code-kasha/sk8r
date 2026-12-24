"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/claude.md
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
from sk8r.trucks.claude.config import (
    HOOK_COMMAND,
    SETTINGS_PATH,
    SHELL_TOOL_MATCHER,
    SKILL_PATH,
    WRITE_TOOL_MATCHER,
)
from sk8r.trucks.claude.setup import check_claude_setup, plan_claude_setup


def _claude_info(_args: tuple[str, ...]) -> dict[str, object]:
    return {
        "truck": "claude",
        "files": [SETTINGS_PATH, SKILL_PATH],
        "hook_command": HOOK_COMMAND,
        "events": ["PreToolUse", "PostToolUse", "PostToolUseFailure", "SessionStart"],
        "write_tool_matcher": WRITE_TOOL_MATCHER,
        "shell_tool_matcher": SHELL_TOOL_MATCHER,
    }


def build_claude_extension() -> Extension:
    return Extension(
        name="claude",
        version="0.1.0",
        api_version=EXTENSION_API_VERSION,
        commands=(CommandSpec("claude-info", "Show Claude Code hook and skill paths", _claude_info),),
        checks=(CheckSpec("claude.hooks", "Claude Code sk8r setup", check_claude_setup),),
        setup_steps=(
            SetupStep("claude.hooks", "claude", "Install Claude Code hooks and skill", plan_claude_setup),
        ),
        guide_topic=GuideTopic(
            "claude",
            "Claude Code truck",
            "Project hooks and a workflow skill for Claude Code.",
            f"Preview with `sk8r --ext claude setup plan --mode project`. Setup merges the sk8r hooks "
            f"into `{SETTINGS_PATH}` and writes `{SKILL_PATH}`. Check the result with "
            "`sk8r --ext claude doctor`.",
        ),
    )
