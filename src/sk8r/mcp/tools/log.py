"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra
Date: 2026-12-26
Docs: src/sk8r/docs/code/mcp.md
"""

from __future__ import annotations

from typing import Any

from sk8r.context import (
    DEFAULT_MAX_LINE_CHARS,
    MAX_IDENTIFIER_CHARS,
    MAX_LINE_CHARS,
    MAX_LOG_READ_BYTES,
    MAX_SECTION_LIMIT,
    MIN_LINE_CHARS,
    ContextOmission,
    bound_identifier,
    clip_text,
    scrub_paths,
)
from sk8r.core.project import Project
from sk8r.core.records.models import LogEntry
from sk8r.core.records.read_log import read_log_tail_bounded
from sk8r.mcp.protocol import ToolResult, read_opt_int, read_opt_str, reject_unknown_keys
from sk8r.mcp.read_helpers import (
    DEFAULT_LOG_TOOL_LIMIT,
    MCP_SCHEMA_VERSION,
    display_record_path,
    omissions_to_list,
    resolve_readable_file,
    resolve_record_paths,
)

_LOG_KEYS = frozenset({"limit", "actor", "max_line_chars"})
_LOG_FILTER_SCAN_LIMIT = 10000


def _unavailable_log(
    *,
    log_path: str,
    log_exists: bool | None,
    actor_filter: str | None,
    omissions: list[ContextOmission],
) -> ToolResult:
    return ToolResult(
        payload={
            "schema_version": MCP_SCHEMA_VERSION,
            "log_path": log_path,
            "available": False,
            "log_exists": log_exists,
            "filtered_actor": actor_filter,
            "entries": [],
            "has_more": False,
            "truncated": any(item.reason == "truncated" for item in omissions),
            "omissions": omissions_to_list(omissions),
        }
    )


def run_sk8r_log(project: Project, arguments: dict[str, Any]) -> ToolResult:
    reject_unknown_keys(arguments, _LOG_KEYS, "sk8r_log")
    limit = read_opt_int(
        arguments, "limit", default=DEFAULT_LOG_TOOL_LIMIT, minimum=1, maximum=MAX_SECTION_LIMIT
    )
    actor_filter = read_opt_str(arguments, "actor", max_chars=MAX_IDENTIFIER_CHARS)
    max_line_chars = read_opt_int(
        arguments,
        "max_line_chars",
        default=DEFAULT_MAX_LINE_CHARS,
        minimum=MIN_LINE_CHARS,
        maximum=MAX_LINE_CHARS,
    )

    records = resolve_record_paths(project, max_line_chars)
    omissions = list(records.omissions)
    log_disp, path_omitted = display_record_path(project, records.log_rel, records.record_rules)
    if path_omitted:
        omissions.append(
            ContextOmission("project", "truncated", f"Oversized log path omitted (>{MAX_IDENTIFIER_CHARS} chars).")
        )
    log_file, outcome = resolve_readable_file(
        project,
        records.log_rel,
        section="log",
        rules=records.record_rules,
        max_line_chars=max_line_chars,
        omissions=omissions,
    )
    if outcome != "ok" or log_file is None:
        return _unavailable_log(
            log_path=log_disp,
            log_exists=False if outcome == "missing" else None,
            actor_filter=actor_filter,
            omissions=omissions,
        )

    read_limit = _LOG_FILTER_SCAN_LIMIT if actor_filter is not None else limit
    try:
        raw_entries, tail_has_more = read_log_tail_bounded(
            log_file, limit=read_limit, max_bytes=MAX_LOG_READ_BYTES
        )
    except OSError as exc:
        detail = scrub_paths(
            f"Could not read log: {exc}",
            project_root=project.project_root,
            state_dir=project.state_dir,
            max_chars=max_line_chars,
        )
        omissions.append(ContextOmission("log", "error", detail))
        return _unavailable_log(
            log_path=log_disp,
            log_exists=True,
            actor_filter=actor_filter,
            omissions=omissions,
        )

    matched = (
        [entry for entry in raw_entries if entry.actor == actor_filter]
        if actor_filter is not None
        else list(raw_entries)
    )
    selected = matched[-limit:]
    has_more = len(matched) > limit or tail_has_more

    any_clipped = False
    any_id_omitted = False
    entries: list[LogEntry] = []
    for entry in selected:
        rec_id, o1 = bound_identifier(entry.record_id, MAX_IDENTIFIER_CHARS)
        ts, o2 = bound_identifier(entry.timestamp, MAX_IDENTIFIER_CHARS)
        actor, o3 = bound_identifier(entry.actor, MAX_IDENTIFIER_CHARS)
        msg, c4 = clip_text(entry.message, max_line_chars)
        any_id_omitted = any_id_omitted or o1 or o2 or o3
        any_clipped = any_clipped or c4
        entries.append(LogEntry(record_id=rec_id or "", timestamp=ts or "", actor=actor or "", message=msg))

    if has_more:
        omissions.append(
            ContextOmission("log", "truncated", f"Showing latest {len(entries)} log entries; older entries omitted.")
        )
    if any_clipped:
        omissions.append(
            ContextOmission("log", "truncated", f"Log entry text clipped to {max_line_chars} characters.")
        )
    if any_id_omitted:
        omissions.append(
            ContextOmission("log", "truncated", f"Oversized log identifier fields omitted (>{MAX_IDENTIFIER_CHARS} chars).")
        )

    return ToolResult(
        payload={
            "schema_version": MCP_SCHEMA_VERSION,
            "log_path": log_disp,
            "available": True,
            "log_exists": True,
            "filtered_actor": actor_filter,
            "entries": [
                {
                    "record_id": item.record_id,
                    "timestamp": item.timestamp,
                    "actor": item.actor,
                    "message": item.message,
                }
                for item in entries
            ],
            "has_more": has_more,
            "truncated": any(item.reason == "truncated" for item in omissions),
            "omissions": omissions_to_list(omissions),
        }
    )
