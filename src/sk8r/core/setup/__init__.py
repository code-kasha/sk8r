"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/setup.md
"""

from sk8r.core.settings.toml_patch import patch_toml_preserving_comments
from sk8r.core.setup.engine import SetupEngine
from sk8r.core.setup.models import (
    VALID_GUARD_CHOICES,
    VALID_MODES,
    PlannedAction,
    SetupContext,
    SetupPlan,
    SetupResult,
    SetupStep,
    SetupStepFailure,
)

__all__ = [
    "VALID_GUARD_CHOICES",
    "VALID_MODES",
    "PlannedAction",
    "SetupContext",
    "SetupEngine",
    "SetupPlan",
    "SetupResult",
    "SetupStep",
    "SetupStepFailure",
    "patch_toml_preserving_comments",
]
