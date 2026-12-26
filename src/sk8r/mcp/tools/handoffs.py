"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: GPT-6.3 Astra, Claude Sonnet 5.6, Gemini Helium (High), Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-27
Docs: src/sk8r/docs/code/mcp.md
"""

from __future__ import annotations

from typing import Any

from sk8r.context import (
    DEFAULT_HANDOFF_LIMIT,
    DEFAULT_MAX_LINE_CHARS,
    MAX_IDENTIFIER_CHARS,
    MAX_LINE_CHARS,
    MAX_SECTION_LIMIT,
    MIN_LINE_CHARS,
    ContextOmission,
    bound_identifier,
    clip_text,
    scrub_paths,
)
from sk8r.core.doctor.private_names import is_private_project_path
from sk8r.core.errors import Sk8rError
from sk8r.core.project import Project
from sk8r.core.records.models import sanitize_display_text
from sk8r.handoff import open_handoff_service
from sk8r.handoff.models import HANDOFF_NOTICE, validate_handoff_id
from sk8r.mcp.protocol import (
    ERR_INVALID_PARAMS,
    RpcError,
    ToolResult,
    read_opt_enum,
    read_opt_int,
    read_opt_str,
    reject_unknown_keys,
)
from sk8r.mcp.read_helpers import (
    MAX_HANDOFF_NOTES_CHARS,
    MCP_SCHEMA_VERSION,
    display_record_path,
    omissions_to_list,
    resolve_record_paths,
)

_HANDOFF_KEYS = frozenset(
    {"action", "status", "to_actor", "limit", "handoff_id", "max_line_chars", "max_notes_chars"}
)
_HANDOFF_ACTIONS = frozenset({"list", "read"})
_HANDOFF_STATUSES = frozenset({"open", "done", "superseded", "all"})


def _bound_optional_id(value: str | None) -> tuple[str | None, bool]:
    if not value:
        return None, False
    return bound_identifier(value, MAX_IDENTIFIER_CHARS)


def sanitize_multiline_text(text: str, max_chars: int) -> tuple[str, bool]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    clean_lines = [sanitize_display_text(line).rstrip() for line in normalized.splitlines()]
    joined = "\n".join(clean_lines).strip()
    if len(joined) <= max_chars:
        return joined, False
    return joined[: max_chars - 3].rstrip() + "...", True


def _unavailable_list(
    *,
    handoffs_path: str,
    status_filter: str,
    to_actor: str | None,
    share_handoffs: bool,
    omissions: list[ContextOmission],
) -> ToolResult:
    return ToolResult(
        payload={
            "schema_version": MCP_SCHEMA_VERSION,
            "action": "list",
            "handoffs_path": handoffs_path,
            "available": False,
            "status_filter": status_filter,
            "filtered_to_actor": to_actor,
            "share_handoffs": share_handoffs,
            "has_more": False,
            "items": [],
            "truncated": any(item.reason == "truncated" for item in omissions),
            "omissions": omissions_to_list(omissions),
        }
    )


def _run_handoff_read(
    project: Project,
    *,
    handoff_id: str,
    handoffs_rel: str,
    handoffs_disp: str,
    share_handoffs: bool,
    max_line_chars: int,
    max_notes_chars: int,
    omissions: list[ContextOmission],
) -> ToolResult:
    try:
        clean_id = validate_handoff_id(handoff_id)
        service = open_handoff_service(
            project, handoffs_path=handoffs_rel, share_handoffs=share_handoffs
        )
        found = service.read(clean_id)
    except (Sk8rError, OSError) as exc:
        detail = scrub_paths(
            str(exc),
            project_root=project.project_root,
            state_dir=project.state_dir,
            max_chars=max_line_chars,
        )
        return ToolResult(is_error=True, text=detail)

    hid, o1 = bound_identifier(found.handoff_id, MAX_IDENTIFIER_CHARS)
    created, o2 = bound_identifier(found.created_at, MAX_IDENTIFIER_CHARS)
    from_actor, o3 = bound_identifier(found.from_actor, MAX_IDENTIFIER_CHARS)
    to_actor, o4 = _bound_optional_id(found.to_actor)
    status, o5 = bound_identifier(found.status, MAX_IDENTIFIER_CHARS)
    branch, o6 = _bound_optional_id(found.branch)
    head, o7 = _bound_optional_id(found.head_commit)
    any_id_omitted = o1 or o2 or o3 or o4 or o5 or o6 or o7

    summary_text, any_clipped = clip_text(found.summary, max_line_chars)
    shown_steps: list[str] = []
    for step in found.next_steps[:MAX_SECTION_LIMIT]:
        clipped, was_clipped = clip_text(step, max_line_chars)
        any_clipped = any_clipped or was_clipped
        shown_steps.append(clipped)
    omitted_steps = max(0, len(found.next_steps) - len(shown_steps))

    shown_refs: list[str] = []
    for ref in found.refs[:MAX_SECTION_LIMIT]:
        clipped, was_clipped = clip_text(ref, max_line_chars)
        any_clipped = any_clipped or was_clipped
        shown_refs.append(clipped)
    omitted_refs = max(0, len(found.refs) - len(shown_refs))

    notes_text, notes_clipped = sanitize_multiline_text(found.notes, max_notes_chars)
    if omitted_steps > 0:
        omissions.append(
            ContextOmission("handoffs", "truncated", f"Showing {len(shown_steps)} of {len(found.next_steps)} handoff next_steps.", omitted_count=omitted_steps)
        )
    if omitted_refs > 0:
        omissions.append(
            ContextOmission("handoffs", "truncated", f"Showing {len(shown_refs)} of {len(found.refs)} handoff refs.", omitted_count=omitted_refs)
        )
    if any_clipped:
        omissions.append(ContextOmission("handoffs", "truncated", f"Handoff text clipped to {max_line_chars} characters."))
    if notes_clipped:
        omissions.append(ContextOmission("handoffs", "truncated", f"Handoff notes clipped to {max_notes_chars} characters."))
    if any_id_omitted:
        omissions.append(ContextOmission("handoffs", "truncated", f"Oversized handoff identifier fields omitted (>{MAX_IDENTIFIER_CHARS} chars)."))

    return ToolResult(
        payload={
            "schema_version": MCP_SCHEMA_VERSION,
            "action": "read",
            "handoffs_path": handoffs_disp,
            "share_handoffs": share_handoffs,
            "handoff": {
                "git_tracked": found.git_tracked,
                "trust_notice": HANDOFF_NOTICE,
                "handoff_id": hid or clean_id,
                "created_at": created or "",
                "from_actor": from_actor or "",
                "to_actor": to_actor,
                "status": status or found.status,
                "summary": summary_text,
                "next_steps": shown_steps,
                "refs": shown_refs,
                "branch": branch,
                "head_commit": head,
                "notes": notes_text,
            },
            "truncated": any(item.reason == "truncated" for item in omissions),
            "omissions": omissions_to_list(omissions),
        }
    )


def run_sk8r_handoffs(project: Project, arguments: dict[str, Any]) -> ToolResult:
    reject_unknown_keys(arguments, _HANDOFF_KEYS, "sk8r_handoffs")
    action = read_opt_enum(arguments, "action", choices=_HANDOFF_ACTIONS, default="list")
    max_line_chars = read_opt_int(
        arguments,
        "max_line_chars",
        default=DEFAULT_MAX_LINE_CHARS,
        minimum=MIN_LINE_CHARS,
        maximum=MAX_LINE_CHARS,
    )
    records = resolve_record_paths(project, max_line_chars)
    omissions = list(records.omissions)
    handoffs_disp, path_omitted = display_record_path(
        project, records.handoffs_rel, records.handoff_rules
    )
    if path_omitted:
        omissions.append(
            ContextOmission("project", "truncated", f"Oversized handoffs path omitted (>{MAX_IDENTIFIER_CHARS} chars).")
        )
    base = project.state_dir if project.local_mode else project.project_root
    is_private = is_private_project_path(
        base, records.handoffs_rel, rules=records.handoff_rules, allow_git_dir=project.local_mode
    )

    if action == "read":
        for forbidden in ("status", "to_actor", "limit"):
            if forbidden in arguments and arguments[forbidden] is not None:
                raise RpcError(ERR_INVALID_PARAMS, f"Invalid params: `{forbidden}` cannot be used with `action='read'`.")
        handoff_id = read_opt_str(arguments, "handoff_id", max_chars=MAX_IDENTIFIER_CHARS)
        if handoff_id is None:
            raise RpcError(ERR_INVALID_PARAMS, "Invalid params: `handoff_id` is required for `action='read'`.")
        max_notes_chars = read_opt_int(
            arguments, "max_notes_chars", default=MAX_HANDOFF_NOTES_CHARS, minimum=MIN_LINE_CHARS, maximum=MAX_HANDOFF_NOTES_CHARS
        )
        if is_private:
            return ToolResult(is_error=True, text="Refused to read private-looking path configured for handoffs.")
        return _run_handoff_read(
            project, handoff_id=handoff_id, handoffs_rel=records.handoffs_rel, handoffs_disp=handoffs_disp,
            share_handoffs=records.share_handoffs, max_line_chars=max_line_chars, max_notes_chars=max_notes_chars, omissions=omissions,
        )

    for forbidden in ("handoff_id", "max_notes_chars"):
        if forbidden in arguments and arguments[forbidden] is not None:
            raise RpcError(ERR_INVALID_PARAMS, f"Invalid params: `{forbidden}` cannot be used with `action='list'`.")
    status_filter = read_opt_enum(arguments, "status", choices=_HANDOFF_STATUSES, default="open")
    to_actor = read_opt_str(arguments, "to_actor", max_chars=MAX_IDENTIFIER_CHARS)
    limit = read_opt_int(arguments, "limit", default=DEFAULT_HANDOFF_LIMIT, minimum=1, maximum=MAX_SECTION_LIMIT)

    if is_private:
        omissions.append(ContextOmission("handoffs", "redacted", "Refused to read private-looking path configured for handoffs."))
        return _unavailable_list(
            handoffs_path=handoffs_disp, status_filter=status_filter, to_actor=to_actor,
            share_handoffs=records.share_handoffs, omissions=omissions,
        )

    try:
        service = open_handoff_service(project, handoffs_path=records.handoffs_rel, share_handoffs=records.share_handoffs)
        raw_items = service.list_summaries(status=None if status_filter == "all" else status_filter, to_actor=to_actor, limit=limit + 1)
    except (Sk8rError, OSError) as exc:
        detail = scrub_paths(str(exc), project_root=project.project_root, state_dir=project.state_dir, max_chars=max_line_chars)
        omissions.append(ContextOmission("handoffs", "error", detail))
        return _unavailable_list(
            handoffs_path=handoffs_disp, status_filter=status_filter, to_actor=to_actor,
            share_handoffs=records.share_handoffs, omissions=omissions,
        )

    has_more = len(raw_items) > limit
    any_clipped = any_id_omitted = False
    items: list[dict[str, Any]] = []
    for item in raw_items[:limit]:
        hid, o1 = bound_identifier(item.handoff_id, MAX_IDENTIFIER_CHARS)
        created, o2 = bound_identifier(item.created_at, MAX_IDENTIFIER_CHARS)
        from_actor, o3 = bound_identifier(item.from_actor, MAX_IDENTIFIER_CHARS)
        item_to, o4 = _bound_optional_id(item.to_actor)
        status_val, o5 = bound_identifier(item.status, MAX_IDENTIFIER_CHARS)
        summary_text, c6 = clip_text(item.summary, max_line_chars)
        branch, o7 = _bound_optional_id(item.branch)
        head, o8 = _bound_optional_id(item.head_commit)
        any_id_omitted = any_id_omitted or o1 or o2 or o3 or o4 or o5 or o7 or o8
        any_clipped = any_clipped or c6
        if hid is not None:
            items.append({
                "git_tracked": item.git_tracked, "trust_notice": HANDOFF_NOTICE,
                "handoff_id": hid, "created_at": created or "", "from_actor": from_actor or "",
                "to_actor": item_to, "status": status_val or item.status, "summary": summary_text,
                "branch": branch, "head_commit": head,
            })

    if has_more:
        omissions.append(ContextOmission("handoffs", "truncated", f"Showing {len(items)} matching handoffs; more exist."))
    if any_clipped:
        omissions.append(ContextOmission("handoffs", "truncated", f"Handoff summary text clipped to {max_line_chars} characters."))
    if any_id_omitted:
        omissions.append(ContextOmission("handoffs", "truncated", f"Oversized handoff identifier fields omitted (>{MAX_IDENTIFIER_CHARS} chars)."))

    return ToolResult(
        payload={
            "schema_version": MCP_SCHEMA_VERSION, "action": "list", "handoffs_path": handoffs_disp,
            "available": True, "status_filter": status_filter, "filtered_to_actor": to_actor,
            "share_handoffs": records.share_handoffs, "has_more": has_more, "items": items,
            "truncated": any(item.reason == "truncated" for item in omissions), "omissions": omissions_to_list(omissions),
        }
    )
