"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/trucks/agy.md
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
from sk8r.trucks.agy.assets import PLUGIN_REL_DIR
from sk8r.trucks.agy.setup_and_checks import (
    agy_info_command,
    check_agy_plugin,
    plan_agy_setup,
)

AGY_GUIDE_CONTENT = (
    f"The `agy` truck installs a native Antigravity plugin under `{PLUGIN_REL_DIR}` "
    "containing `plugin.json`, root `hooks.json` (camelCase protojson for `PreToolUse` "
    "and `SessionStart`), and `skills/sk8r/SKILL.md`. Run `sk8r --ext agy setup plan` "
    "and `sk8r --ext agy setup apply` to install it, and `sk8r --ext agy doctor` to "
    "verify plugin integrity."
)


def build_agy_extension() -> Extension:
    return Extension(
        name="agy",
        version="0.1.0",
        api_version=EXTENSION_API_VERSION,
        commands=(
            CommandSpec(
                name="agy-info",
                summary="Show Antigravity plugin paths and hook contract",
                handler=agy_info_command,
            ),
        ),
        checks=(
            CheckSpec(
                code="agy.plugin",
                title="Antigravity sk8r plugin health",
                run=check_agy_plugin,
            ),
        ),
        setup_steps=(
            SetupStep(
                step_id="agy.plugin",
                owner="agy",
                title="Install Antigravity sk8r plugin",
                plan_fn=plan_agy_setup,
            ),
        ),
        guide_topic=GuideTopic(
            slug="agy",
            title="Antigravity (agy) truck",
            summary="Native Antigravity plugin, PreToolUse write guard, and SessionStart context.",
            content=AGY_GUIDE_CONTENT,
        ),
    )
