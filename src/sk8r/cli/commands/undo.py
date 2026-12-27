"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (High)
Date: 2026-12-27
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
from sk8r.cli.models import EXIT_ERROR, EXIT_OK, CliUsageError
from sk8r.core.errors import UndoError, UnsafePathError
from sk8r.core.project import Project
from sk8r.core.undo.models import UndoPlan
from sk8r.core.undo.resolve import recovery_digest


def _older_line(plan: UndoPlan) -> list[str]:
    if not plan.older_count:
        return []
    return [f"Older changes that stay: {plan.older_count}. Add `--all` to include them."]


def _refuse_unreviewed_older_change(plan: UndoPlan, args: argparse.Namespace) -> None:
    if args.undo_all or args.dry_run or not args.yes or args.expect_digest is not None:
        return
    if not plan.actionable_count or (plan.items[0].will_undo and not plan.damaged):
        return
    newest = plan.items[0]
    problem = (
        "Part of the undo history is damaged, so the latest change isn't certain"
        if plan.damaged
        else f"The latest change, to `{newest.record.relative_path}`, can't be taken back: {newest.reason}"
    )
    raise UndoError(
        f"sk8r: nothing was undone. {problem}. `sk8r undo preview` shows what can be taken back. If that's "
        "what you want, pass its digest with `--expect-digest`.",
        message_id="core.20k",
    )


def _format_undo_plan_lines(plan: UndoPlan) -> list[str]:
    if plan.is_empty and not plan.damaged:
        return ["Nothing to undo."]
    lines = [f"Undo plan: {plan.actionable_count} actionable of {len(plan.items)}"]
    for item in plan.items:
        tag = "undo" if item.will_undo else "skip"
        rec = item.record
        reason = f" ({item.reason})" if item.reason else ""
        lines.append(f"[{tag}] {rec.record_id} {rec.kind} {rec.relative_path}{reason}")
    lines.extend(_older_line(plan))
    lines.append(f"Digest: {undo_plan_digest(plan)}")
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
    plan = project.undo.plan_undo(latest_only=not args.undo_all)
    emit_output(_format_undo_plan_lines(plan), undo_plan_to_dict(plan), as_json=args.json)
    return EXIT_OK


def cmd_undo_restore(project: Project, args: argparse.Namespace) -> int:
    if project.local_mode:
        raise UnsafePathError(
            "sk8r: local mode keeps project files untouched; undo restore can't run with --local.",
            message_id="core.09d",
        )
    plan = project.undo.plan_undo(latest_only=not args.undo_all)
    if args.expect_digest is not None and undo_plan_digest(plan) != args.expect_digest:
        raise UndoError(
            "sk8r: undo plan changed since preview. Run `sk8r undo preview` again, with the same `--all` choice.",
            message_id="core.20k",
        )
    _refuse_unreviewed_older_change(plan, args)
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
        if outcome.kept_path is not None:
            lines.append(f"  copy of what was removed: {outcome.kept_path}")
    lines.extend(_older_line(plan))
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


def _approve_resolve(
    project: Project,
    record_ids: tuple[str, ...] | None,
    args: argparse.Namespace,
) -> tuple[str | None, dict[str, object] | None]:
    if not args.yes or args.dry_run:
        return args.expect_digest, None
    if not record_ids and not args.resolve_all:
        raise CliUsageError("Specify `--id <record_id>` or `--all` with `--yes`.")
    preview, _, _ = project.undo.resolve_recovery_markers(
        record_ids=record_ids,
        resolve_all=bool(args.resolve_all),
        dry_run=True,
        expect_digest=args.expect_digest,
    )
    if not preview or (not record_ids and args.expect_digest is None):
        return args.expect_digest, None
    digest = recovery_digest(preview)
    action_payload: dict[str, object] = {
        "action": "undo.resolve",
        "project_root": str(project.project_root),
        "record_ids": [marker.record_id for marker in preview],
        "markers_digest": digest,
    }
    enforce_before_action(project, "undo resolve", action_payload)
    return digest, action_payload


def cmd_undo_resolve(project: Project, args: argparse.Namespace) -> int:
    record_ids = tuple(args.record_ids) if args.record_ids else None
    digest, action_payload = _approve_resolve(project, record_ids, args)
    targets, corrupt, cleared = project.undo.resolve_recovery_markers(
        record_ids=record_ids,
        resolve_all=bool(args.resolve_all),
        confirmed=bool(args.yes),
        dry_run=bool(args.dry_run),
        expect_digest=digest,
    )
    after_failures = (
        dispatch_after_action(project, action_payload) if action_payload is not None and cleared else ()
    )
    corrupt_left = bool(corrupt) and not record_ids and not args.dry_run
    ok = bool(args.dry_run) or (len(cleared) == len(targets) and not corrupt_left)
    markers_digest = recovery_digest(targets)
    if not targets and not corrupt:
        lines = ["No unresolved recovery markers."]
    elif args.dry_run:
        lines = [f"Dry run: {len(targets)} recovery marker(s) would be cleared."]
        for marker in targets:
            lines.append(
                f"[would-clear] {marker.record_id} {marker.kind} {marker.relative_path} ({marker.reason})"
            )
        if targets:
            lines.append(f"Digest: {markers_digest}")
    else:
        lines = [f"Cleared {len(cleared)} of {len(targets)} recovery marker(s)."]
        for marker in targets:
            tag = "cleared" if marker.record_id in cleared else "unchanged"
            lines.append(f"[{tag}] {marker.record_id} {marker.kind} {marker.relative_path}")
    for bad_path in corrupt:
        lines.append(f"[corrupt] {bad_path.name} (inspect and remove manually)")
    if corrupt_left:
        lines.append(f"Incomplete: {len(corrupt)} corrupt recovery marker(s) still need attention.")
    for failure in after_failures:
        lines.append(f"[warn] {failure.name} ({failure.stage}): {failure.reason}")
    payload = {
        "ok": ok,
        "dry_run": bool(args.dry_run),
        "markers_digest": markers_digest,
        "cleared_ids": list(cleared),
        "markers": [
            {
                "record_id": m.record_id,
                "relative_path": m.relative_path,
                "kind": m.kind,
                "backup_path": m.backup_path,
                "has_full_backup": m.has_full_backup,
                "reason": m.reason,
                "marker_path": str(m.marker_path),
            }
            for m in targets
        ],
        "corrupt_markers": [str(p) for p in corrupt],
    }
    if after_failures:
        payload["extension_failures"] = [
            {"name": f.name, "stage": f.stage, "reason": f.reason} for f in after_failures
        ]
    emit_output(lines, payload, as_json=args.json)
    return EXIT_OK if ok else EXIT_ERROR
