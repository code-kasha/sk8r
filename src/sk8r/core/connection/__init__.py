"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/connection.md
"""

from sk8r.core.connection.models import (
    EXTENSION_API_VERSION,
    VALID_MOMENTS,
    CheckSpec,
    CommandSpec,
    Extension,
    ExtensionFailure,
    GuideTopic,
    MomentDecision,
    MomentSpec,
)
from sk8r.core.connection.registry import CoreConnection

__all__ = [
    "EXTENSION_API_VERSION",
    "VALID_MOMENTS",
    "CheckSpec",
    "CommandSpec",
    "CoreConnection",
    "Extension",
    "ExtensionFailure",
    "GuideTopic",
    "MomentDecision",
    "MomentSpec",
]
