"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode), Claude Sonnet 5.6, Gemini Helium (High), Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-27
Docs: src/sk8r/docs/code/context.md
"""

from __future__ import annotations

from sk8r.context.models import (
    MAX_IDENTIFIER_CHARS,
    ContextOmission,
    ContextOptions,
    HandoffBrief,
    bound_identifier,
    clip_text,
    scrub_paths,
)
from sk8r.core.doctor.private_names import PrivacyRules, is_private_project_path
from sk8r.core.errors import Sk8rError
from sk8r.core.project import Project
from sk8r.handoff import HandoffSummary, open_handoff_service

_MAX_FILTERED_HANDOFF_SCAN = 1000


def _bound_optional_id(value: str | None) -> tuple[str | None, bool]:
    if not value:
        return None, False
    return bound_identifier(value, MAX_IDENTIFIER_CHARS)


def collect_handoffs(
    project: Project,
    handoffs_rel: str,
    share_handoffs: bool,
    options: ContextOptions,
    omissions: list[ContextOmission],
    *,
    rules: PrivacyRules | None = None,
) -> HandoffBrief:
    base = project.state_dir if project.local_mode else project.project_root
    if is_private_project_path(base, handoffs_rel, rules=rules, allow_git_dir=project.local_mode):
        omissions.append(
            ContextOmission(
                section="handoffs",
                reason="redacted",
                detail="Refused to read private-looking path configured for handoffs.",
            )
        )
        return HandoffBrief(
            available=False,
            open_count=None,
            omitted_count=None,
            filtered_to_actor=options.to_actor,
            share_handoffs=share_handoffs,
        )

    count_capped = False
    scan_limit = max(options.handoff_limit + 1, _MAX_FILTERED_HANDOFF_SCAN)
    try:
        service = open_handoff_service(
            project,
            handoffs_path=handoffs_rel,
            share_handoffs=share_handoffs,
        )
        if options.to_actor is None and options.handoff_limit == 0:
            open_count = service.count_open()
            raw_items: tuple[HandoffSummary, ...] = ()
        elif options.to_actor is None:
            matched = service.list_summaries(status="open", limit=options.handoff_limit + 1)
            raw_items = matched[: options.handoff_limit]
            open_count = len(matched) if len(matched) <= options.handoff_limit else service.count_open()
        else:
            matched = service.list_summaries(
                status="open",
                to_actor=options.to_actor,
                limit=scan_limit + 1,
            )
            if len(matched) > scan_limit:
                count_capped = True
                open_count = scan_limit
            else:
                open_count = len(matched)
            raw_items = matched[: options.handoff_limit] if options.handoff_limit > 0 else ()
    except (Sk8rError, OSError) as exc:
        detail = scrub_paths(
            str(exc),
            project_root=project.project_root,
            state_dir=project.state_dir,
            max_chars=options.max_line_chars,
        )
        omissions.append(ContextOmission(section="handoffs", reason="error", detail=detail))
        return HandoffBrief(
            available=False,
            open_count=None,
            omitted_count=None,
            filtered_to_actor=options.to_actor,
            share_handoffs=share_handoffs,
        )

    any_clipped = False
    any_id_omitted = False
    items: list[HandoffSummary] = []
    for item in raw_items:
        hid, o1 = bound_identifier(item.handoff_id, MAX_IDENTIFIER_CHARS)
        created, o2 = bound_identifier(item.created_at, MAX_IDENTIFIER_CHARS)
        from_actor, o3 = bound_identifier(item.from_actor, MAX_IDENTIFIER_CHARS)
        to_actor, o4 = _bound_optional_id(item.to_actor)
        status, o5 = bound_identifier(item.status, MAX_IDENTIFIER_CHARS)
        summary_text, c6 = clip_text(item.summary, options.max_line_chars)
        branch, o7 = _bound_optional_id(item.branch)
        head, o8 = _bound_optional_id(item.head_commit)
        any_id_omitted = any_id_omitted or o1 or o2 or o3 or o4 or o5 or o7 or o8
        any_clipped = any_clipped or c6
        if hid is None:
            continue
        items.append(
            HandoffSummary(
                handoff_id=hid,
                created_at=created or "",
                from_actor=from_actor or "",
                to_actor=to_actor,
                status=status or item.status,
                summary=summary_text,
                branch=branch,
                head_commit=head,
                git_tracked=item.git_tracked,
            )
        )

    omitted_count: int | None = None if count_capped else max(0, open_count - len(items))
    if options.handoff_limit == 0:
        detail = (
            f"{open_count} open handoffs omitted by handoff_limit=0."
            if open_count > 0
            else "Open handoff items omitted by handoff_limit=0."
        )
        omissions.append(
            ContextOmission(
                section="handoffs",
                reason="disabled",
                detail=detail,
                omitted_count=omitted_count if (omitted_count or 0) > 0 else None,
            )
        )
    elif omitted_count is not None and omitted_count > 0:
        omissions.append(
            ContextOmission(
                section="handoffs",
                reason="truncated",
                detail=f"Showing {len(items)} of {open_count} open handoffs.",
                omitted_count=omitted_count,
            )
        )
    if count_capped:
        omissions.append(
            ContextOmission(
                section="handoffs",
                reason="truncated",
                detail=f"Filtered open handoff count capped at {scan_limit}; more matching handoffs exist.",
            )
        )
    if any_clipped:
        omissions.append(
            ContextOmission(
                section="handoffs",
                reason="truncated",
                detail=f"Handoff summary text clipped to {options.max_line_chars} characters.",
            )
        )
    if any_id_omitted:
        omissions.append(
            ContextOmission(
                section="handoffs",
                reason="truncated",
                detail=f"Oversized handoff identifier fields omitted (>{MAX_IDENTIFIER_CHARS} chars).",
            )
        )

    return HandoffBrief(
        available=True,
        open_count=open_count,
        items=tuple(items),
        omitted_count=omitted_count,
        filtered_to_actor=options.to_actor,
        share_handoffs=share_handoffs,
    )
