"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse

from sk8r.cli.extensions.loader import dispatch_after_action, enforce_before_action
from sk8r.cli.format import (
    damaged_record_to_dict,
    emit_output,
    undo_plan_digest,
    undo_plan_to_dict,
    undo_record_to_dict,
    undo_result_to_dict,
)
from sk8r.cli.models import EXIT_OK
from sk8r.core.errors import UndoError, UnsafePathError
from sk8r.core.project import Project
from sk8r.core.undo.models import UndoPlan


def _format_undo_plan_lines(plan: UndoPlan) -> list[str]:
    if plan.is_empty and not plan.damaged:
        return ["Nothing to undo."]
    lines = [f"Undo plan: {plan.actionable_count} actionable of {len(plan.items)}"]
    for item in plan.items:
        tag = "undo" if item.will_undo else "skip"
        rec = item.record
        reason = f" ({item.reason})" if item.reason else ""
        lines.append(f"[{tag}] {rec.record_id} {rec.kind} {rec.relative_path}{reason}")
    for damaged in plan.damaged:
        lines.append(f"[damaged] line {damaged.line_number}: {damaged.reason}")
    return lines


def cmd_undo_list(project: Project, args: argparse.Namespace) -> int:
    active, damaged = project.undo.load_active_records()
    lines = [f"{r.record_id} {r.kind} {r.relative_path} ({r.command})" for r in active]
    for d in damaged:
        lines.append(f"[damaged] line {d.line_number}: {d.reason}")
    if not lines:
        lines = ["No undo records."]
    emit_output(
        lines,
        {
            "records": [undo_record_to_dict(r) for r in active],
            "damaged": [damaged_record_to_dict(d) for d in damaged],
        },
        as_json=args.json,
    )
    return EXIT_OK


def cmd_undo_preview(project: Project, args: argparse.Namespace) -> int:
    plan = project.undo.plan_undo()
    emit_output(_format_undo_plan_lines(plan), undo_plan_to_dict(plan), as_json=args.json)
    return EXIT_OK


def cmd_undo_restore(project: Project, args: argparse.Namespace) -> int:
    if project.local_mode:
        raise UnsafePathError(
            "sk8r: local mode keeps project files untouched; undo restore can't run with --local.",
            message_id="core.09d",
        )
    plan = project.undo.plan_undo()
    if args.expect_digest is not None and undo_plan_digest(plan) != args.expect_digest:
        raise UndoError(
            "sk8r: undo plan changed since preview. Run `sk8r undo preview` again to review.",
            message_id="core.20k",
        )
    action_payload = {
        "action": "undo.restore",
        "project_root": str(project.project_root),
        "plan_digest": undo_plan_digest(plan),
        "actionable_count": plan.actionable_count,
    }
    if args.yes and not args.dry_run and not plan.is_empty:
        enforce_before_action(project, "undo restore", action_payload)
    result = project.undo.apply_undo(plan, confirmed=args.yes, dry_run=args.dry_run)
    after_failures = (
        dispatch_after_action(project, action_payload)
        if not args.dry_run and not result.cancelled and result.undone_count > 0
        else ()
    )
    lines = [result.message]
    for outcome in result.outcomes:
        tag = "undone" if outcome.undone else "skipped"
        reason = f" ({outcome.reason})" if outcome.reason else ""
        lines.append(f"[{tag}] {outcome.record.record_id} {outcome.record.relative_path}{reason}")
    for damaged in result.damaged:
        lines.append(f"[damaged] line {damaged.line_number}: {damaged.reason}")
    for failure in after_failures:
        lines.append(f"[warn] {failure.name} ({failure.stage}): {failure.reason}")
    payload = undo_result_to_dict(result, dry_run=args.dry_run)
    if after_failures:
        payload["extension_failures"] = [
            {"name": f.name, "stage": f.stage, "reason": f.reason} for f in after_failures
        ]
    emit_output(lines, payload, as_json=args.json)
    return EXIT_OK
