"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), GPT-6.3 Astra, Claude Opus 5.5, Claude Opus 5.6, Claude Sonnet 5.6, Gemini Helium (High), Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-27
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse
from typing import Any

from sk8r.cli.extensions.loader import dispatch_after_action, enforce_before_action
from sk8r.cli.format import emit_output
from sk8r.cli.models import EXIT_OK, CliUsageError
from sk8r.core.errors import GitError
from sk8r.core.project import Project
from sk8r.handoff import Handoff, HandoffSummary, open_handoff_service
from sk8r.handoff.models import HANDOFF_NOTICE

_MISSING_HINT = "If you expected a handoff, check the clock and the project's share_handoffs setting."


def handoff_summary_to_dict(summary: HandoffSummary) -> dict[str, Any]:
    return {
        "handoff_id": summary.handoff_id,
        "git_tracked": summary.git_tracked,
        "trust_notice": HANDOFF_NOTICE,
        "created_at": summary.created_at,
        "from_actor": summary.from_actor,
        "to_actor": summary.to_actor,
        "status": summary.status,
        "summary": summary.summary,
        "branch": summary.branch,
        "head_commit": summary.head_commit,
    }


def handoff_to_dict(handoff: Handoff) -> dict[str, Any]:
    return {
        "handoff_id": handoff.handoff_id,
        "git_tracked": handoff.git_tracked,
        "trust_notice": HANDOFF_NOTICE,
        "created_at": handoff.created_at,
        "from_actor": handoff.from_actor,
        "to_actor": handoff.to_actor,
        "status": handoff.status,
        "summary": handoff.summary,
        "next_steps": list(handoff.next_steps),
        "refs": list(handoff.refs),
        "branch": handoff.branch,
        "head_commit": handoff.head_commit,
        "notes": handoff.notes,
    }


def _format_handoff_lines(handoff: Handoff) -> list[str]:
    target = f" -> {handoff.to_actor}" if handoff.to_actor else ""
    origin = " [Git-tracked]" if handoff.git_tracked else ""
    lines = [
        HANDOFF_NOTICE,
        f"Handoff {handoff.handoff_id}{origin} [{handoff.status}] ({handoff.from_actor}{target})",
        f"Created: {handoff.created_at}",
        f"Summary: {handoff.summary}",
    ]
    if handoff.branch or handoff.head_commit:
        head_short = handoff.head_commit[:7] if handoff.head_commit else "none"
        lines.append(f"Git: {handoff.branch or 'detached'} ({head_short})")
    if handoff.next_steps:
        lines.append("Next steps:")
        lines.extend(f"- {step}" for step in handoff.next_steps)
    if handoff.refs:
        lines.append("Refs:")
        lines.extend(f"- {ref}" for ref in handoff.refs)
    if handoff.notes:
        lines.append(f"Notes: {handoff.notes}")
    return lines


def _detect_git_context(project: Project) -> tuple[str | None, str | None]:
    try:
        repo = project.git()
        return repo.current_branch(), repo.head_commit()
    except GitError:
        return None, None


def cmd_handoff_write(project: Project, args: argparse.Namespace) -> int:
    branch = args.branch
    head_commit = args.head_commit
    if branch is None and head_commit is None:
        branch, head_commit = _detect_git_context(project)
    action_payload = {
        "action": "handoff.write",
        "project_root": str(project.project_root),
        "from_actor": args.from_actor,
        "to_actor": args.to_actor,
        "summary": args.summary,
    }
    enforce_before_action(project, "handoff write", action_payload)
    created = open_handoff_service(project).create(
        from_actor=args.from_actor,
        to_actor=args.to_actor,
        summary=args.summary,
        next_steps=tuple(args.next_steps or ()),
        refs=tuple(args.refs or ()),
        branch=branch,
        head_commit=head_commit,
        notes=args.notes or "",
    )
    after_failures = dispatch_after_action(
        project,
        {**action_payload, "handoff_id": created.handoff_id},
    )
    lines = _format_handoff_lines(created)
    for failure in after_failures:
        lines.append(f"[warn] {failure.name} ({failure.stage}): {failure.reason}")
    payload = handoff_to_dict(created)
    if after_failures:
        payload["extension_failures"] = [
            {"name": f.name, "stage": f.stage, "reason": f.reason} for f in after_failures
        ]
    emit_output(lines, payload, as_json=args.json)
    return EXIT_OK


def cmd_handoff_latest(project: Project, args: argparse.Namespace) -> int:
    found = open_handoff_service(project).latest(to_actor=args.to_actor, status=args.status)
    if found is None:
        emit_output(["No matching handoff.", _MISSING_HINT], {"found": False, "handoff": None}, as_json=args.json)
        return EXIT_OK
    emit_output(
        _format_handoff_lines(found),
        {"found": True, "handoff": handoff_to_dict(found)},
        as_json=args.json,
    )
    return EXIT_OK


def cmd_handoff_list(project: Project, args: argparse.Namespace) -> int:
    if args.limit < 1:
        raise CliUsageError("--limit must be at least 1.")
    summaries = open_handoff_service(project).list_summaries(
        status=args.status,
        to_actor=args.to_actor,
        limit=args.limit,
    )
    lines = [HANDOFF_NOTICE] if summaries else []
    for item in summaries:
        target = f" -> {item.to_actor}" if item.to_actor else ""
        origin = " [Git-tracked]" if item.git_tracked else ""
        lines.append(
            f"{item.handoff_id}{origin} [{item.status}] ({item.from_actor}{target}) {item.summary}"
        )
    if not lines:
        lines = ["No handoffs.", _MISSING_HINT]
    emit_output(
        lines,
        {"handoffs": [handoff_summary_to_dict(item) for item in summaries]},
        as_json=args.json,
    )
    return EXIT_OK


def cmd_handoff_read(project: Project, args: argparse.Namespace) -> int:
    found = open_handoff_service(project).read(args.handoff_id)
    emit_output(_format_handoff_lines(found), handoff_to_dict(found), as_json=args.json)
    return EXIT_OK


def cmd_handoff_close(project: Project, args: argparse.Namespace) -> int:
    action_payload = {
        "action": "handoff.close",
        "project_root": str(project.project_root),
        "handoff_id": args.handoff_id,
        "status": args.status,
    }
    enforce_before_action(project, "handoff close", action_payload)
    updated = open_handoff_service(project).close(args.handoff_id, status=args.status)
    after_failures = dispatch_after_action(project, action_payload)
    lines = _format_handoff_lines(updated)
    for failure in after_failures:
        lines.append(f"[warn] {failure.name} ({failure.stage}): {failure.reason}")
    payload = handoff_to_dict(updated)
    if after_failures:
        payload["extension_failures"] = [
            {"name": f.name, "stage": f.stage, "reason": f.reason} for f in after_failures
        ]
    emit_output(lines, payload, as_json=args.json)
    return EXIT_OK
