"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), GPT-6.3 Astra, Claude Opus 5.5, Claude Opus 5.6, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/handoff.md
"""

from __future__ import annotations

from sk8r.handoff.adapters.markdown import (
    DEFAULT_HANDOFFS_REL,
    MarkdownHandoffStorage,
    parse_handoff_markdown,
    parse_handoff_summary,
    render_handoff_markdown,
)
from sk8r.handoff.models import (
    CLOSE_STATUSES,
    HANDOFF_STATUSES,
    Handoff,
    HandoffSummary,
    format_utc_timestamp,
    generate_handoff_id,
    handoff_to_summary,
    validate_handoff,
    validate_handoff_id,
    validate_handoff_status,
)
from sk8r.handoff.protocol import (
    HandoffStorage,
    ShareableStorage,
    StorageFactory,
    get_storage_backend,
    list_storage_backends,
    register_storage_backend,
)
from sk8r.handoff.service import HandoffService, open_handoff_service

__all__ = [
    "CLOSE_STATUSES",
    "DEFAULT_HANDOFFS_REL",
    "HANDOFF_STATUSES",
    "Handoff",
    "HandoffService",
    "HandoffStorage",
    "HandoffSummary",
    "MarkdownHandoffStorage",
    "ShareableStorage",
    "StorageFactory",
    "format_utc_timestamp",
    "generate_handoff_id",
    "get_storage_backend",
    "handoff_to_summary",
    "list_storage_backends",
    "open_handoff_service",
    "parse_handoff_markdown",
    "parse_handoff_summary",
    "register_storage_backend",
    "render_handoff_markdown",
    "validate_handoff",
    "validate_handoff_id",
    "validate_handoff_status",
]
