"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/settings.md
"""

from __future__ import annotations

from typing import Any

from sk8r.core.settings.models import SettingSpec

_GUARD_LEVEL_RANK = {"off": 0, "soft": 1, "strict": 2}


def _guard_level_rank(value: Any) -> int:
    return _GUARD_LEVEL_RANK.get(str(value), 0)


def _bool_false_is_stricter(value: Any) -> int:
    return 0 if bool(value) else 1


def default_core_specs() -> tuple[SettingSpec, ...]:
    return (
        SettingSpec(
            section="project",
            key="name",
            kind="name",
            default="project",
            description="Project identifier",
            single_line=True,
        ),
        SettingSpec(
            section="project",
            key="kind",
            kind="choice",
            default="code",
            choices=("code", "general"),
            description="Whether the project is code or general files",
        ),
        SettingSpec(
            section="project",
            key="mode",
            kind="choice",
            default="project",
            choices=("project", "local"),
            description="Whether sk8r writes files in the project or stays in local state only",
        ),
        SettingSpec(
            section="project",
            key="records_branch",
            kind="str",
            default="",
            allow_empty=True,
            single_line=True,
            description="Branch holding shared project records",
        ),
        SettingSpec(
            section="project",
            key="plan",
            kind="path",
            default="TODO.md",
            description="Relative path to the project plan",
        ),
        SettingSpec(
            section="project",
            key="log",
            kind="path",
            default="log.md",
            description="Relative path to the append-only project log",
        ),
        SettingSpec(
            section="project",
            key="handoffs",
            kind="path",
            default=".sk8r/handoffs",
            description="Relative path to the project handoffs folder",
        ),
        SettingSpec(
            section="project",
            key="share_handoffs",
            kind="bool",
            default=False,
            description="Whether handoffs may be committed; when off, sk8r keeps them out of Git",
        ),
        SettingSpec(
            section="safety",
            key="guard_level",
            kind="choice",
            default="strict",
            choices=("off", "soft", "strict"),
            description="Safety guard level; projects may only make this stricter",
            safety_rank=_guard_level_rank,
        ),
        SettingSpec(
            section="safety",
            key="allow_external_writes",
            kind="bool",
            default=False,
            description="Whether sk8r may ask to write outside the project folder; projects may only make this stricter",
            safety_rank=_bool_false_is_stricter,
        ),
    )
