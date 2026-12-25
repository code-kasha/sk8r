"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/antigravity.md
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
from sk8r.trucks.antigravity.assets import PLUGIN_REL_DIR
from sk8r.trucks.antigravity.setup_and_checks import (
    antigravity_info_command,
    check_antigravity_plugin,
    plan_antigravity_setup,
)

ANTIGRAVITY_GUIDE_CONTENT = (
    f"The `antigravity` truck installs a native Antigravity plugin under `{PLUGIN_REL_DIR}` "
    "containing `plugin.json`, root `hooks.json` (camelCase protojson for `PreToolUse` "
    "and `SessionStart`), and `skills/sk8r/SKILL.md`. Run `sk8r --ext antigravity setup plan` "
    "and `sk8r --ext antigravity setup apply` to install it, and `sk8r --ext antigravity doctor` to "
    "verify plugin integrity."
)


def build_antigravity_extension() -> Extension:
    return Extension(
        name="antigravity",
        version="0.1.0",
        api_version=EXTENSION_API_VERSION,
        commands=(
            CommandSpec(
                name="antigravity-info",
                summary="Show Antigravity plugin paths and hook contract",
                handler=antigravity_info_command,
            ),
        ),
        checks=(
            CheckSpec(
                code="antigravity.plugin",
                title="Antigravity sk8r plugin health",
                run=check_antigravity_plugin,
            ),
        ),
        setup_steps=(
            SetupStep(
                step_id="antigravity.plugin",
                owner="antigravity",
                title="Install Antigravity sk8r plugin",
                plan_fn=plan_antigravity_setup,
            ),
        ),
        guide_topic=GuideTopic(
            slug="antigravity",
            title="Antigravity truck",
            summary="Native Antigravity plugin, PreToolUse write guard, and SessionStart context.",
            content=ANTIGRAVITY_GUIDE_CONTENT,
        ),
    )
