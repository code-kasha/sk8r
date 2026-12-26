"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/context.md
"""

from __future__ import annotations

from sk8r.context.format import context_to_dict, format_context_lines
from sk8r.context.models import (
    CONTEXT_OMISSION_REASONS,
    CONTEXT_OMISSION_SECTIONS,
    CONTEXT_SCHEMA_VERSION,
    DEFAULT_HANDOFF_LIMIT,
    DEFAULT_HEALTH_LIMIT,
    DEFAULT_LOG_LIMIT,
    DEFAULT_MAX_LINE_CHARS,
    DEFAULT_PULSE_ITEM_LIMIT,
    DEFAULT_TEAMMATE_LIMIT,
    MAX_IDENTIFIER_CHARS,
    MAX_LINE_CHARS,
    MAX_LOG_READ_BYTES,
    MAX_PLAN_READ_BYTES,
    MAX_SECTION_LIMIT,
    MAX_TEAMMATE_LIMIT,
    MIN_LINE_CHARS,
    ContextOmission,
    ContextOptions,
    GitBrief,
    HandoffBrief,
    HealthBrief,
    HealthFindingBrief,
    LogBrief,
    ProjectContext,
    ProjectIdentity,
    PulseBrief,
    TeamBrief,
    TeammateBrief,
    bound_identifier,
    clip_text,
    scrub_paths,
    validate_context_options,
)
from sk8r.context.service import build_project_context

__all__ = [
    "CONTEXT_OMISSION_REASONS",
    "CONTEXT_OMISSION_SECTIONS",
    "CONTEXT_SCHEMA_VERSION",
    "DEFAULT_HANDOFF_LIMIT",
    "DEFAULT_HEALTH_LIMIT",
    "DEFAULT_LOG_LIMIT",
    "DEFAULT_MAX_LINE_CHARS",
    "DEFAULT_PULSE_ITEM_LIMIT",
    "DEFAULT_TEAMMATE_LIMIT",
    "MAX_IDENTIFIER_CHARS",
    "MAX_LINE_CHARS",
    "MAX_LOG_READ_BYTES",
    "MAX_PLAN_READ_BYTES",
    "MAX_SECTION_LIMIT",
    "MAX_TEAMMATE_LIMIT",
    "MIN_LINE_CHARS",
    "ContextOmission",
    "ContextOptions",
    "GitBrief",
    "HandoffBrief",
    "HealthBrief",
    "HealthFindingBrief",
    "LogBrief",
    "ProjectContext",
    "ProjectIdentity",
    "PulseBrief",
    "TeamBrief",
    "TeammateBrief",
    "bound_identifier",
    "build_project_context",
    "clip_text",
    "context_to_dict",
    "format_context_lines",
    "scrub_paths",
    "validate_context_options",
]
