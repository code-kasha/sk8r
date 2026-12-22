"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/settings.md
"""

from sk8r.core.settings.defaults import default_core_specs
from sk8r.core.settings.models import (
    SUPPORTED_SCHEMA_VERSION,
    LoadedSettings,
    ResolvedSetting,
    SettingSpec,
)
from sk8r.core.settings.store import SettingsStore
from sk8r.core.settings.validate import validate_setting_value

__all__ = [
    "SUPPORTED_SCHEMA_VERSION",
    "LoadedSettings",
    "ResolvedSetting",
    "SettingSpec",
    "SettingsStore",
    "default_core_specs",
    "validate_setting_value",
]
