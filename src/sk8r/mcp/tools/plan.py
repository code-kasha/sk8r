"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra
Date: 2026-12-26
Docs: src/sk8r/docs/code/mcp.md
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sk8r.context import (
    DEFAULT_MAX_LINE_CHARS,
    DEFAULT_PULSE_ITEM_LIMIT,
    MAX_IDENTIFIER_CHARS,
    MAX_LINE_CHARS,
    MAX_PLAN_READ_BYTES,
    MAX_SECTION_LIMIT,
    MIN_LINE_CHARS,
    ContextOmission,
    bound_identifier,
    clip_text,
    scrub_paths,
)
from sk8r.core.project import Project
from sk8r.core.records.models import PulseWarning, sanitize_display_text
from sk8r.core.records.pulse_format import (
    collect_pulse_warnings,
    is_utf8_text,
    parse_pulse_block,
    parse_task_statuses,
)
from sk8r.mcp.protocol import ToolResult, read_opt_enum, read_opt_int, reject_unknown_keys
from sk8r.mcp.read_helpers import (
    DEFAULT_PLAN_TASK_LIMIT,
    MCP_SCHEMA_VERSION,
    display_record_path,
    omissions_to_list,
    resolve_readable_file,
    resolve_record_paths,
)

_PLAN_KEYS = frozenset({"status", "task_limit", "pulse_item_limit", "max_line_chars"})
_PLAN_STATUSES = frozenset({"all", "open", "done"})
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_CHECKBOX_RE = re.compile(r"^\s*-\s*\[([ xX])\]\s+(.*)$")
_TASK_ID_RE = re.compile(r"^((?=[A-Za-z0-9._-]*\d)[A-Za-z][A-Za-z0-9._-]*)\b(?::|\s+)?(.*)$")


@dataclass(frozen=True)
class PlanTask:
    task_id: str | None
    done: bool
    text: str
    section: str | None


def _update_fence(line: str, fence: tuple[str, int] | None) -> tuple[str, int] | None:
    match = _FENCE_RE.match(line)
    if not match:
        return fence
    marker = match.group(1)
    char, length = marker[0], len(marker)
    if fence is None:
        return (char, length)
    if char == fence[0] and length >= fence[1] and not line.strip().lstrip(char):
        return None
    return fence


def parse_plan_tasks(plan_text: str, *, max_line_chars: int) -> tuple[tuple[PlanTask, ...], bool, bool]:
    tasks: list[PlanTask] = []
    fence: tuple[str, int] | None = None
    current_section: str | None = None
    any_clipped = any_id_omitted = False

    for line in plan_text.splitlines():
        new_fence = _update_fence(line, fence)
        if new_fence != fence:
            fence = new_fence
            continue
        if fence is not None:
            continue
        heading = _HEADING_RE.match(line.strip())
        if heading:
            sec_text, sec_clipped = clip_text(heading.group(2), max_line_chars)
            any_clipped = any_clipped or sec_clipped
            current_section = sec_text or None
            continue
        checkbox = _CHECKBOX_RE.match(line)
        if not checkbox:
            continue
        done = checkbox.group(1).lower() == "x"
        body = checkbox.group(2).strip()
        task_id: str | None = None
        text_body = body
        id_match = _TASK_ID_RE.match(body)
        if id_match:
            bounded_id, omitted = bound_identifier(id_match.group(1), MAX_IDENTIFIER_CHARS)
            any_id_omitted = any_id_omitted or omitted
            task_id = bounded_id
            text_body = id_match.group(2).strip() or body
        clipped_text, text_clipped = clip_text(text_body, max_line_chars)
        any_clipped = any_clipped or text_clipped
        tasks.append(PlanTask(task_id=task_id, done=done, text=clipped_text, section=current_section))

    return tuple(tasks), any_clipped, any_id_omitted


def _empty_pulse(state: str, *, truncated: bool = False) -> dict[str, Any]:
    return {
        "available": False, "state": state, "in_progress": [], "total_in_progress": 0,
        "next_step": None, "warnings": [], "truncated": truncated,
    }


def _unavailable_plan(
    plan_path: str, plan_exists: bool | None, state: str, status_filter: str, omissions: list[ContextOmission]
) -> ToolResult:
    return ToolResult(
        payload={
            "schema_version": MCP_SCHEMA_VERSION, "plan_path": plan_path, "available": False,
            "plan_exists": plan_exists, "state": state, "status_filter": status_filter,
            "pulse": _empty_pulse(state), "total_tasks": None, "open_count": None,
            "done_count": None, "omitted_count": None, "tasks": [],
            "truncated": any(item.reason == "truncated" for item in omissions),
            "omissions": omissions_to_list(omissions),
        }
    )


def _build_plan_pulse(
    text: str,
    plan_rel: str,
    *,
    oversized: bool,
    pulse_item_limit: int,
    max_line_chars: int,
    omissions: list[ContextOmission],
) -> dict[str, Any]:
    found, raw_in_progress, raw_next, _ = parse_pulse_block(text)
    if not found:
        if oversized:
            omissions.append(ContextOmission("pulse", "truncated", f"No `## Pulse` section found within the {MAX_PLAN_READ_BYTES}-byte cap."))
            return _empty_pulse("truncated", truncated=True)
        omissions.append(ContextOmission("pulse", "missing", "Plan has no `## Pulse` section."))
        return _empty_pulse("resting")

    clean_in_progress = tuple(sanitize_display_text(item) for item in raw_in_progress)
    clean_next = sanitize_display_text(raw_next) if raw_next is not None else None
    raw_warnings = collect_pulse_warnings(plan_rel, clean_in_progress, clean_next, parse_task_statuses(text))
    any_clipped = False
    shown_items: list[str] = []
    for item in clean_in_progress[:pulse_item_limit]:
        clipped, was_clipped = clip_text(item, max_line_chars)
        any_clipped = any_clipped or was_clipped
        shown_items.append(clipped)

    clipped_next: str | None = None
    if clean_next is not None:
        clipped_next, next_clipped = clip_text(clean_next, max_line_chars)
        any_clipped = any_clipped or next_clipped

    shown_warnings: list[PulseWarning] = []
    for warn in raw_warnings[:pulse_item_limit]:
        clipped_msg, warn_clipped = clip_text(warn.message, max_line_chars)
        any_clipped = any_clipped or warn_clipped
        shown_warnings.append(PulseWarning(code=warn.code, message=clipped_msg))

    omitted_items = max(0, len(clean_in_progress) - len(shown_items))
    omitted_warnings = max(0, len(raw_warnings) - len(shown_warnings))
    if omitted_items > 0:
        omissions.append(
            ContextOmission("pulse", "truncated", f"Showing {len(shown_items)} of {len(clean_in_progress)} in-progress Pulse items.", omitted_count=omitted_items)
        )
    if omitted_warnings > 0:
        omissions.append(
            ContextOmission("pulse", "truncated", f"Showing {len(shown_warnings)} of {len(raw_warnings)} Pulse warnings.", omitted_count=omitted_warnings)
        )
    if any_clipped:
        omissions.append(ContextOmission("pulse", "truncated", f"Pulse text clipped to {max_line_chars} characters."))

    return {
        "available": True,
        "state": "beating" if clean_in_progress else "resting",
        "in_progress": shown_items,
        "total_in_progress": len(clean_in_progress),
        "next_step": clipped_next,
        "warnings": [{"code": w.code, "message": w.message} for w in shown_warnings],
        "truncated": any_clipped or oversized or omitted_items > 0 or omitted_warnings > 0,
    }


def run_sk8r_plan(project: Project, arguments: dict[str, Any]) -> ToolResult:
    reject_unknown_keys(arguments, _PLAN_KEYS, "sk8r_plan")
    status_filter = read_opt_enum(arguments, "status", choices=_PLAN_STATUSES, default="all")
    task_limit = read_opt_int(arguments, "task_limit", default=DEFAULT_PLAN_TASK_LIMIT, minimum=0, maximum=MAX_SECTION_LIMIT)
    pulse_item_limit = read_opt_int(arguments, "pulse_item_limit", default=DEFAULT_PULSE_ITEM_LIMIT, minimum=0, maximum=MAX_SECTION_LIMIT)
    max_line_chars = read_opt_int(arguments, "max_line_chars", default=DEFAULT_MAX_LINE_CHARS, minimum=MIN_LINE_CHARS, maximum=MAX_LINE_CHARS)

    records = resolve_record_paths(project, max_line_chars)
    omissions = list(records.omissions)
    plan_disp, path_omitted = display_record_path(project, records.plan_rel, records.record_rules)
    if path_omitted:
        omissions.append(ContextOmission("project", "truncated", f"Oversized plan path omitted (>{MAX_IDENTIFIER_CHARS} chars)."))
    plan_file, outcome = resolve_readable_file(
        project, records.plan_rel, section="pulse", rules=records.record_rules, max_line_chars=max_line_chars, omissions=omissions
    )
    if outcome != "ok" or plan_file is None:
        return _unavailable_plan(plan_disp, False if outcome == "missing" else None, outcome, status_filter, omissions)

    try:
        with plan_file.open("rb") as handle:
            raw = handle.read(MAX_PLAN_READ_BYTES + 1)
    except OSError as exc:
        detail = scrub_paths(f"Could not read plan: {exc}", project_root=project.project_root, state_dir=project.state_dir, max_chars=max_line_chars)
        omissions.append(ContextOmission("pulse", "error", detail))
        return _unavailable_plan(plan_disp, True, "unreadable", status_filter, omissions)

    oversized = len(raw) > MAX_PLAN_READ_BYTES
    body = raw[:MAX_PLAN_READ_BYTES]
    if not is_utf8_text(body, complete=not oversized):
        omissions.append(ContextOmission("pulse", "error", "Configured plan file is not UTF-8 text."))
        return _unavailable_plan(plan_disp, True, "unreadable", status_filter, omissions)

    text = body.decode("utf-8", errors="replace")
    pulse_payload = _build_plan_pulse(
        text, plan_disp, oversized=oversized, pulse_item_limit=pulse_item_limit, max_line_chars=max_line_chars, omissions=omissions
    )
    all_tasks, tasks_clipped, ids_omitted = parse_plan_tasks(text, max_line_chars=max_line_chars)
    open_count = sum(1 for item in all_tasks if not item.done)
    done_count = len(all_tasks) - open_count
    filtered = (
        [item for item in all_tasks if not item.done]
        if status_filter == "open"
        else ([item for item in all_tasks if item.done] if status_filter == "done" else list(all_tasks))
    )
    shown_tasks = filtered[:task_limit]
    omitted_tasks = max(0, len(filtered) - len(shown_tasks))
    if oversized:
        omissions.append(ContextOmission("pulse", "truncated", f"Plan read capped at {MAX_PLAN_READ_BYTES} bytes."))
    if omitted_tasks > 0:
        omissions.append(ContextOmission("pulse", "truncated", f"Showing {len(shown_tasks)} of {len(filtered)} matching plan tasks.", omitted_count=omitted_tasks))
    if tasks_clipped:
        omissions.append(ContextOmission("pulse", "truncated", f"Plan task text clipped to {max_line_chars} characters."))
    if ids_omitted:
        omissions.append(ContextOmission("pulse", "truncated", f"Oversized plan task identifiers omitted (>{MAX_IDENTIFIER_CHARS} chars)."))

    return ToolResult(
        payload={
            "schema_version": MCP_SCHEMA_VERSION, "plan_path": plan_disp, "available": True,
            "plan_exists": True, "state": pulse_payload["state"], "status_filter": status_filter,
            "pulse": pulse_payload, "total_tasks": len(all_tasks), "open_count": open_count,
            "done_count": done_count, "omitted_count": omitted_tasks,
            "tasks": [{"id": item.task_id, "done": item.done, "text": item.text, "section": item.section} for item in shown_tasks],
            "truncated": any(item.reason == "truncated" for item in omissions),
            "omissions": omissions_to_list(omissions),
        }
    )
