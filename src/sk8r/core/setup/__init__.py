"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/setup.md
"""

from sk8r.core.settings.toml import patch_toml_preserving_comments
from sk8r.core.setup.engine import SetupEngine
from sk8r.core.setup.local import has_saved_local_setup
from sk8r.core.setup.models import (
    VALID_GUARD_CHOICES,
    VALID_MODES,
    PlannedAction,
    SetupContext,
    SetupPlan,
    SetupResult,
    SetupStep,
    SetupStepFailure,
    SharedFile,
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
    "SharedFile",
    "has_saved_local_setup",
    "patch_toml_preserving_comments",
]
