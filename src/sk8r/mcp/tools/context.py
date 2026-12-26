"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra
Date: 2026-12-26
Docs: src/sk8r/docs/code/mcp.md
"""

from __future__ import annotations

from typing import Any

from sk8r.context import (
    DEFAULT_HANDOFF_LIMIT,
    DEFAULT_HEALTH_LIMIT,
    DEFAULT_LOG_LIMIT,
    DEFAULT_MAX_LINE_CHARS,
    DEFAULT_PULSE_ITEM_LIMIT,
    DEFAULT_TEAMMATE_LIMIT,
    MAX_IDENTIFIER_CHARS,
    MAX_LINE_CHARS,
    MAX_SECTION_LIMIT,
    MAX_TEAMMATE_LIMIT,
    MIN_LINE_CHARS,
    ContextOptions,
    build_project_context,
    context_to_dict,
    validate_context_options,
)
from sk8r.core.project import Project
from sk8r.mcp.protocol import (
    ERR_INVALID_PARAMS,
    RpcError,
    ToolResult,
    read_opt_bool,
    read_opt_int,
    read_opt_str,
    reject_unknown_keys,
)

_CONTEXT_KEYS = frozenset(
    {
        "log_limit",
        "handoff_limit",
        "health_limit",
        "pulse_item_limit",
        "teammate_limit",
        "max_line_chars",
        "include_health",
        "to_actor",
    }
)


def run_sk8r_context(project: Project, arguments: dict[str, Any]) -> ToolResult:
    reject_unknown_keys(arguments, _CONTEXT_KEYS, "sk8r_context")
    options = ContextOptions(
        log_limit=read_opt_int(
            arguments, "log_limit", default=DEFAULT_LOG_LIMIT, minimum=0, maximum=MAX_SECTION_LIMIT
        ),
        handoff_limit=read_opt_int(
            arguments,
            "handoff_limit",
            default=DEFAULT_HANDOFF_LIMIT,
            minimum=0,
            maximum=MAX_SECTION_LIMIT,
        ),
        health_limit=read_opt_int(
            arguments,
            "health_limit",
            default=DEFAULT_HEALTH_LIMIT,
            minimum=0,
            maximum=MAX_SECTION_LIMIT,
        ),
        pulse_item_limit=read_opt_int(
            arguments,
            "pulse_item_limit",
            default=DEFAULT_PULSE_ITEM_LIMIT,
            minimum=0,
            maximum=MAX_SECTION_LIMIT,
        ),
        teammate_limit=read_opt_int(
            arguments,
            "teammate_limit",
            default=DEFAULT_TEAMMATE_LIMIT,
            minimum=0,
            maximum=MAX_TEAMMATE_LIMIT,
        ),
        max_line_chars=read_opt_int(
            arguments,
            "max_line_chars",
            default=DEFAULT_MAX_LINE_CHARS,
            minimum=MIN_LINE_CHARS,
            maximum=MAX_LINE_CHARS,
        ),
        include_health=read_opt_bool(arguments, "include_health", default=True),
        to_actor=read_opt_str(arguments, "to_actor", max_chars=MAX_IDENTIFIER_CHARS),
    )
    try:
        validated = validate_context_options(options)
    except ValueError as exc:
        raise RpcError(ERR_INVALID_PARAMS, f"Invalid params: {exc}") from exc
    brief = build_project_context(project, options=validated)
    return ToolResult(payload=context_to_dict(brief))
