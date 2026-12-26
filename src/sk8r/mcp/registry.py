"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra
Date: 2026-12-26
Docs: src/sk8r/docs/code/mcp.md
"""

from __future__ import annotations

from collections.abc import Callable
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
)
from sk8r.core.project import Project
from sk8r.mcp.protocol import ERR_INVALID_PARAMS, RpcError, ToolDefinition, ToolResult
from sk8r.mcp.read_helpers import (
    DEFAULT_DOC_MAX_CHARS,
    DEFAULT_DOCTOR_LIMIT,
    DEFAULT_LOG_TOOL_LIMIT,
    DEFAULT_PLAN_TASK_LIMIT,
    MAX_DOC_MAX_CHARS,
    MAX_HANDOFF_NOTES_CHARS,
    MIN_DOC_MAX_CHARS,
)
from sk8r.mcp.tools import (
    run_sk8r_context,
    run_sk8r_docs,
    run_sk8r_doctor,
    run_sk8r_handoffs,
    run_sk8r_log,
    run_sk8r_plan,
)

ToolHandler = Callable[[Project, dict[str, Any]], ToolResult]

READONLY_ANNOTATIONS: dict[str, Any] = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

TOOL_NAMES = (
    "sk8r_context",
    "sk8r_plan",
    "sk8r_log",
    "sk8r_handoffs",
    "sk8r_docs",
    "sk8r_doctor",
)

_HANDLERS: dict[str, ToolHandler] = {
    "sk8r_context": run_sk8r_context,
    "sk8r_plan": run_sk8r_plan,
    "sk8r_log": run_sk8r_log,
    "sk8r_handoffs": run_sk8r_handoffs,
    "sk8r_docs": run_sk8r_docs,
    "sk8r_doctor": run_sk8r_doctor,
}


def _int_prop(description: str, *, minimum: int, maximum: int, default: int) -> dict[str, Any]:
    return {"type": "integer", "description": description, "minimum": minimum, "maximum": maximum, "default": default}


def _str_prop(description: str, *, enum: list[str] | None = None, default: str | None = None) -> dict[str, Any]:
    prop: dict[str, Any] = {"type": "string", "description": description}
    if enum is not None:
        prop["enum"] = enum
    else:
        prop["maxLength"] = MAX_IDENTIFIER_CHARS
    if default is not None:
        prop["default"] = default
    return prop


def _line_chars_prop() -> dict[str, Any]:
    return _int_prop(
        "Maximum characters per single-line text field.",
        minimum=MIN_LINE_CHARS,
        maximum=MAX_LINE_CHARS,
        default=DEFAULT_MAX_LINE_CHARS,
    )


def _schema(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "additionalProperties": False}


def build_tool_definitions() -> tuple[ToolDefinition, ...]:
    return (
        ToolDefinition(
            name="sk8r_context",
            title="Project Context Briefing",
            description=(
                "Read a compact, bounded, privacy-redacted project briefing (identity, Git counts, "
                "Pulse, recent log, open handoffs, teammates, and optional quick health) for the pinned project."
            ),
            input_schema=_schema(
                {
                    "log_limit": _int_prop("Maximum recent log entries.", minimum=0, maximum=MAX_SECTION_LIMIT, default=DEFAULT_LOG_LIMIT),
                    "handoff_limit": _int_prop("Maximum open handoff summaries.", minimum=0, maximum=MAX_SECTION_LIMIT, default=DEFAULT_HANDOFF_LIMIT),
                    "health_limit": _int_prop("Maximum lightweight health findings.", minimum=0, maximum=MAX_SECTION_LIMIT, default=DEFAULT_HEALTH_LIMIT),
                    "pulse_item_limit": _int_prop("Maximum in-progress Pulse items and warnings.", minimum=0, maximum=MAX_SECTION_LIMIT, default=DEFAULT_PULSE_ITEM_LIMIT),
                    "teammate_limit": _int_prop("Maximum active teammates and leads.", minimum=0, maximum=MAX_TEAMMATE_LIMIT, default=DEFAULT_TEAMMATE_LIMIT),
                    "max_line_chars": _line_chars_prop(),
                    "include_health": {"type": "boolean", "description": "Whether to run lightweight quick health checks.", "default": True},
                    "to_actor": _str_prop("Filter open handoffs to one recipient actor."),
                }
            ),
            annotations=dict(READONLY_ANNOTATIONS),
        ),
        ToolDefinition(
            name="sk8r_plan",
            title="Project Plan & Pulse",
            description="Read the pinned project's Pulse status and bounded checklist tasks from its configured plan file.",
            input_schema=_schema(
                {
                    "status": _str_prop("Filter checklist tasks by completion status.", enum=["all", "open", "done"], default="all"),
                    "task_limit": _int_prop("Maximum checklist tasks to return.", minimum=0, maximum=MAX_SECTION_LIMIT, default=DEFAULT_PLAN_TASK_LIMIT),
                    "pulse_item_limit": _int_prop("Maximum in-progress Pulse items and warnings.", minimum=0, maximum=MAX_SECTION_LIMIT, default=DEFAULT_PULSE_ITEM_LIMIT),
                    "max_line_chars": _line_chars_prop(),
                }
            ),
            annotations=dict(READONLY_ANNOTATIONS),
        ),
        ToolDefinition(
            name="sk8r_log",
            title="Project Activity Log",
            description="Read a bounded tail of decision and activity entries from the pinned project's configured log file.",
            input_schema=_schema(
                {
                    "limit": _int_prop("Maximum recent log entries to return.", minimum=1, maximum=MAX_SECTION_LIMIT, default=DEFAULT_LOG_TOOL_LIMIT),
                    "actor": _str_prop("Optional exact actor filter."),
                    "max_line_chars": _line_chars_prop(),
                }
            ),
            annotations=dict(READONLY_ANNOTATIONS),
        ),
        ToolDefinition(
            name="sk8r_handoffs",
            title="Session Handoffs",
            description="List bounded session handoff summaries or read one handoff by validated ID for the pinned project.",
            input_schema=_schema(
                {
                    "action": _str_prop("Whether to list handoff summaries or read a single handoff.", enum=["list", "read"], default="list"),
                    "status": _str_prop("Status filter when action is 'list'.", enum=["open", "done", "superseded", "all"], default="open"),
                    "to_actor": _str_prop("Recipient actor filter when action is 'list'."),
                    "limit": _int_prop("Maximum handoff summaries when action is 'list'.", minimum=1, maximum=MAX_SECTION_LIMIT, default=DEFAULT_HANDOFF_LIMIT),
                    "handoff_id": _str_prop("Validated handoff ID required when action is 'read'."),
                    "max_line_chars": _line_chars_prop(),
                    "max_notes_chars": _int_prop("Maximum characters for handoff notes when action is 'read'.", minimum=MIN_LINE_CHARS, maximum=MAX_HANDOFF_NOTES_CHARS, default=MAX_HANDOFF_NOTES_CHARS),
                }
            ),
            annotations=dict(READONLY_ANNOTATIONS),
        ),
        ToolDefinition(
            name="sk8r_docs",
            title="Packaged sk8r Documentation",
            description="List or read offline packaged sk8r documentation topics.",
            input_schema=_schema(
                {
                    "action": _str_prop("List available topics or read one Markdown doc topic.", enum=["list", "read"]),
                    "topic": _str_prop("Packaged Markdown topic path (for example 'INDEX.md' or 'using/setup.md')."),
                    "max_chars": _int_prop("Maximum characters to return when reading a topic.", minimum=MIN_DOC_MAX_CHARS, maximum=MAX_DOC_MAX_CHARS, default=DEFAULT_DOC_MAX_CHARS),
                }
            ),
            annotations=dict(READONLY_ANNOTATIONS),
        ),
        ToolDefinition(
            name="sk8r_doctor",
            title="Project Health Checks",
            description="Run read-only sk8r Doctor checks on the pinned project with private and host paths redacted.",
            input_schema=_schema(
                {
                    "quick": {"type": "boolean", "description": "Run fast checks only when true, or full read-only checks when false.", "default": True},
                    "limit": _int_prop("Maximum findings to return (broken before tidy).", minimum=0, maximum=MAX_SECTION_LIMIT, default=DEFAULT_DOCTOR_LIMIT),
                    "max_line_chars": _line_chars_prop(),
                }
            ),
            annotations=dict(READONLY_ANNOTATIONS),
        ),
    )


def tool_definition_to_dict(definition: ToolDefinition) -> dict[str, Any]:
    return {
        "name": definition.name,
        "title": definition.title,
        "description": definition.description,
        "inputSchema": definition.input_schema,
        "annotations": definition.annotations,
    }


def dispatch_tool_call(
    project: Project,
    name: str,
    arguments: dict[str, Any],
) -> ToolResult:
    handler = _HANDLERS.get(name)
    if handler is None:
        raise RpcError(ERR_INVALID_PARAMS, f"Unknown tool: {name}")
    return handler(project, arguments)
