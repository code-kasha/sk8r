"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/doctor.md
"""

from sk8r.core.doctor.engine import Doctor
from sk8r.core.doctor.models import (
    VALID_DOCTOR_GROUPS,
    VALID_HOOK_STATES,
    DoctorFinding,
    DoctorNote,
    DoctorReport,
    HookSpec,
    HookStatus,
)
from sk8r.core.doctor.private_files import staged_private_paths
from sk8r.core.doctor.private_names import PrivacyRules, privacy_rules

__all__ = [
    "VALID_DOCTOR_GROUPS",
    "VALID_HOOK_STATES",
    "Doctor",
    "DoctorFinding",
    "DoctorNote",
    "DoctorReport",
    "HookSpec",
    "HookStatus",
    "PrivacyRules",
    "privacy_rules",
    "staged_private_paths",
]
