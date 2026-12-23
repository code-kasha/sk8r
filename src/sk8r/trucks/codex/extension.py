"""
Written by: GPT-6.2 Sol
Reviewed by: GPT-6.3 Astra, Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/trucks/codex.md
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
from sk8r.trucks.codex.config import HOOK_COMMAND, HOOKS_PATH, PATCH_MATCHER, SKILL_PATH
from sk8r.trucks.codex.setup import check_codex_setup, plan_codex_setup


def _codex_info(args: tuple[str, ...]) -> dict[str, object]:
    return {
        "truck": "codex",
        "files": [HOOKS_PATH, SKILL_PATH],
        "hook_command": HOOK_COMMAND,
        "events": ["PreToolUse", "SessionStart"],
        "write_tool_matcher": PATCH_MATCHER,
    }


def build_codex_extension() -> Extension:
    return Extension(
        name="codex",
        commands=(CommandSpec("codex-info", "Show Codex hook and skill paths", _codex_info),),
        checks=(CheckSpec("codex.hooks", "Codex sk8r setup", check_codex_setup),),
        setup_steps=(
            SetupStep("codex.hooks", "codex", "Install Codex hooks and skill", plan_codex_setup),
        ),
        guide_topic=GuideTopic(
            "codex",
            "Codex truck",
            "Repository-local hooks and the sk8r-codex workflow skill.",
            "Preview with `sk8r --ext codex setup plan --mode project`. Apply the reviewed "
            "plan, then review the hooks in Codex. Use `sk8r --ext codex doctor` to verify "
            "the definitions, hook executable, and committed policy.",
        ),
        api_version=EXTENSION_API_VERSION,
    )
