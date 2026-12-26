"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode), Claude Sonnet 5.6, Gemini Helium (High), Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-27
Docs: src/sk8r/docs/code/context.md
"""

from __future__ import annotations

from typing import Any

from sk8r.context.models import ProjectContext
from sk8r.handoff.models import HANDOFF_NOTICE


def context_to_dict(brief: ProjectContext) -> dict[str, Any]:
    return {
        "schema_version": brief.schema_version,
        "truncated": brief.truncated,
        "project": {
            "name": brief.project.name,
            "kind": brief.project.kind,
            "mode": brief.project.mode,
            "config_source": brief.project.config_source,
            "records_branch": brief.project.records_branch,
            "plan_path": brief.project.plan_path,
            "log_path": brief.project.log_path,
            "handoffs_path": brief.project.handoffs_path,
            "share_handoffs": brief.project.share_handoffs,
        },
        "git": {
            "available": brief.git.available,
            "branch": brief.git.branch,
            "head_commit": brief.git.head_commit,
            "is_clean": brief.git.is_clean,
            "staged_count": brief.git.staged_count,
            "unstaged_count": brief.git.unstaged_count,
            "untracked_count": brief.git.untracked_count,
            "is_worktree": brief.git.is_worktree,
            "error": brief.git.error,
        },
        "pulse": {
            "available": brief.pulse.available,
            "plan_exists": brief.pulse.plan_exists,
            "state": brief.pulse.state,
            "in_progress": list(brief.pulse.in_progress),
            "total_in_progress": brief.pulse.total_in_progress,
            "next_step": brief.pulse.next_step,
            "warnings": [
                {"code": warn.code, "message": warn.message} for warn in brief.pulse.warnings
            ],
            "truncated": brief.pulse.truncated,
        },
        "log": {
            "available": brief.log.available,
            "log_exists": brief.log.log_exists,
            "entries": [
                {
                    "record_id": entry.record_id,
                    "timestamp": entry.timestamp,
                    "actor": entry.actor,
                    "message": entry.message,
                }
                for entry in brief.log.entries
            ],
            "has_more": brief.log.has_more,
            "truncated": brief.log.truncated,
        },
        "handoffs": {
            "trust_notice": HANDOFF_NOTICE,
            "available": brief.handoffs.available,
            "open_count": brief.handoffs.open_count,
            "omitted_count": brief.handoffs.omitted_count,
            "filtered_to_actor": brief.handoffs.filtered_to_actor,
            "share_handoffs": brief.handoffs.share_handoffs,
            "items": [
                {
                    "handoff_id": item.handoff_id,
                    "git_tracked": item.git_tracked,
                    "created_at": item.created_at,
                    "from_actor": item.from_actor,
                    "to_actor": item.to_actor,
                    "status": item.status,
                    "summary": item.summary,
                    "branch": item.branch,
                    "head_commit": item.head_commit,
                }
                for item in brief.handoffs.items
            ],
        },
        "team": {
            "configured": brief.team.configured,
            "verified": brief.team.verified,
            "leads": list(brief.team.leads),
            "agreement_path": brief.team.agreement_path,
            "total_active": brief.team.total_active,
            "omitted_count": brief.team.omitted_count,
            "teammates": [
                {
                    "identifier": member.identifier,
                    "display_name": member.display_name,
                    "model": member.model,
                    "role": member.role,
                    "is_lead": member.is_lead,
                    "active": member.active,
                }
                for member in brief.team.teammates
            ],
        },
        "health": {
            "available": brief.health.available,
            "is_healthy": brief.health.is_healthy,
            "broken_count": brief.health.broken_count,
            "tidy_count": brief.health.tidy_count,
            "omitted_count": brief.health.omitted_count,
            "checks_run": list(brief.health.checks_run),
            "findings": [
                {
                    "code": item.code,
                    "group": item.group,
                    "summary": item.summary,
                    "path": item.path,
                }
                for item in brief.health.findings
            ],
        },
        "omissions": [
            {
                "section": item.section,
                "reason": item.reason,
                "detail": item.detail,
                "omitted_count": item.omitted_count,
            }
            for item in brief.omissions
        ],
    }


def format_context_lines(brief: ProjectContext) -> tuple[str, ...]:
    lines: list[str] = []
    rec_branch = f" · records={brief.project.records_branch}" if brief.project.records_branch else ""
    lines.append(
        f"Project: {brief.project.name} [{brief.project.kind}, {brief.project.mode}, config={brief.project.config_source}]{rec_branch}"
    )

    if brief.git.available:
        branch_label = brief.git.branch or "detached"
        head_short = brief.git.head_commit[:7] if brief.git.head_commit else "none"
        state_label = "clean" if brief.git.is_clean else "dirty"
        counts = (
            f"staged={brief.git.staged_count}, "
            f"unstaged={brief.git.unstaged_count}, "
            f"untracked={brief.git.untracked_count}"
        )
        lines.append(f"Git: {branch_label} ({head_short}) · {state_label} ({counts})")
    else:
        detail = brief.git.error or "not a Git repository"
        lines.append(f"Git: unavailable ({detail})")

    if brief.pulse.available:
        next_label = brief.pulse.next_step or "not set"
        lines.append(
            f"Pulse: {brief.pulse.state} ({brief.pulse.total_in_progress} in progress) · Next: {next_label}"
        )
        for item in brief.pulse.in_progress:
            lines.append(f"  - {item}")
        for warn in brief.pulse.warnings:
            lines.append(f"  [warn] {warn.code}: {warn.message}")
    else:
        lines.append(f"Pulse: unavailable ({brief.pulse.state})")

    if brief.log.available:
        more_label = " (older omitted)" if brief.log.has_more else ""
        lines.append(f"Log ({len(brief.log.entries)} recent{more_label}):")
        if brief.log.entries:
            for entry in brief.log.entries:
                prefix = f"{entry.timestamp} [{entry.actor}] " if entry.timestamp else ""
                lines.append(f"  - {prefix}{entry.message}")
        else:
            lines.append("  - none")
    else:
        lines.append("Log: unavailable")

    if brief.handoffs.available and brief.handoffs.open_count is not None:
        to_part = f" for {brief.handoffs.filtered_to_actor}" if brief.handoffs.filtered_to_actor else ""
        omitted_part = f" ({brief.handoffs.omitted_count} omitted)" if brief.handoffs.omitted_count else ""
        lines.append(f"Handoffs: {brief.handoffs.open_count} open{to_part}{omitted_part}")
        if brief.handoffs.items:
            lines.append(f"  {HANDOFF_NOTICE}")
        for item in brief.handoffs.items:
            target = f" -> {item.to_actor}" if item.to_actor else ""
            origin = " [Git-tracked]" if item.git_tracked else ""
            lines.append(f"  - {item.handoff_id}{origin} ({item.from_actor}{target}): {item.summary}")
    else:
        lines.append("Handoffs: unavailable")

    if brief.team.configured:
        verify_label = "verified" if brief.team.verified else "unverified"
        leads_label = ", ".join(brief.team.leads) if brief.team.leads else "none"
        lines.append(
            f"Team ({verify_label}, {brief.team.total_active} active; leads: {leads_label}):"
        )
        for member in brief.team.teammates:
            lead_tag = " [lead]" if member.is_lead else ""
            role_part = f" - {member.role}" if member.role else ""
            lines.append(f"  - {member.display_name} ({member.identifier}){lead_tag}{role_part}")
    else:
        lines.append("Team: not configured")

    if brief.health.available:
        status_label = "ok" if brief.health.is_healthy else "broken"
        lines.append(
            f"Health (quick): {status_label} ({brief.health.broken_count} broken, {brief.health.tidy_count} tidy)"
        )
        for finding in brief.health.findings:
            where = f" ({finding.path})" if finding.path else ""
            lines.append(f"  - [{finding.group}] {finding.code}{where}: {finding.summary}")
    else:
        health_reason = next(
            (item.reason for item in brief.omissions if item.section == "health"),
            "unavailable",
        )
        label = "skipped" if health_reason == "disabled" else "unavailable"
        lines.append(f"Health: {label}")

    if brief.omissions:
        lines.append(f"Omissions ({len(brief.omissions)}):")
        for item in brief.omissions:
            lines.append(f"  - [{item.section}:{item.reason}] {item.detail}")

    return tuple(lines)
