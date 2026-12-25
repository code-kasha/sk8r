"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/antigravity.md
"""

from sk8r.trucks.antigravity.assets import (
    HOOK_COMMAND,
    PLUGIN_HOOKS_REL,
    PLUGIN_MANIFEST_REL,
    PLUGIN_REL_DIR,
    PLUGIN_SKILL_REL,
    WRITE_TOOL_MATCHER,
)
from sk8r.trucks.antigravity.extension import build_antigravity_extension

__all__ = [
    "HOOK_COMMAND",
    "PLUGIN_HOOKS_REL",
    "PLUGIN_MANIFEST_REL",
    "PLUGIN_REL_DIR",
    "PLUGIN_SKILL_REL",
    "WRITE_TOOL_MATCHER",
    "build_antigravity_extension",
]
