"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse

from sk8r.cli.extensions.loader import dispatch_after_action, enforce_before_action
from sk8r.cli.format import emit_output, log_entry_to_dict, pulse_to_dict
from sk8r.cli.models import EXIT_OK, CliUsageError
from sk8r.core.project import Project


def cmd_pulse_read(project: Project, args: argparse.Namespace) -> int:
    pulse = project.records().read_pulse(chat_id=args.chat_id, new_chat=args.new_chat)
    lines = [pulse.format_line()]
    for item in pulse.in_progress:
        lines.append(f"- {item}")
    for warning in pulse.visible_warnings:
        lines.append(f"[warn] {warning.code}: {warning.message}")
    emit_output(lines, pulse_to_dict(pulse), as_json=args.json)
    return EXIT_OK


def cmd_pulse_set(project: Project, args: argparse.Namespace) -> int:
    if (
        args.in_progress is None
        and not args.clear_in_progress
        and args.next_step is None
        and not args.clear_next
    ):
        raise CliUsageError(
            "Pass at least one of --in-progress, --clear-in-progress, --next, or --clear-next."
        )
    if args.clear_in_progress:
        in_progress: tuple[str, ...] | None = ()
    elif args.in_progress is not None:
        in_progress = tuple(args.in_progress)
    else:
        in_progress = None
    action_payload = {
        "action": "pulse.set",
        "project_root": str(project.project_root),
        "in_progress": in_progress,
        "next_step": args.next_step,
        "clear_next": bool(args.clear_next),
    }
    enforce_before_action(project, "pulse set", action_payload)
    records = project.records()
    receipt = records.update_pulse(
        in_progress=in_progress,
        next_step=args.next_step,
        clear_next=args.clear_next,
    )
    after_failures = dispatch_after_action(
        project, {**action_payload, "record_id": receipt.record_id}
    )
    pulse = records.read_pulse()
    lines = [pulse.format_line()]
    for failure in after_failures:
        lines.append(f"[warn] {failure.name} ({failure.stage}): {failure.reason}")
    payload = pulse_to_dict(pulse)
    payload["record_id"] = receipt.record_id
    if after_failures:
        payload["extension_failures"] = [
            {"name": f.name, "stage": f.stage, "reason": f.reason} for f in after_failures
        ]
    emit_output(lines, payload, as_json=args.json)
    return EXIT_OK


def cmd_log_read(project: Project, args: argparse.Namespace) -> int:
    if args.limit < 1:
        raise CliUsageError("--limit must be at least 1.")
    entries = project.records().read_log_tail(limit=args.limit)
    lines = [f"{e.timestamp} [{e.actor}] {e.message}" for e in entries]
    if not lines:
        lines = ["No log entries."]
    emit_output(
        lines,
        {"entries": [log_entry_to_dict(e) for e in entries]},
        as_json=args.json,
    )
    return EXIT_OK


def cmd_log_append(project: Project, args: argparse.Namespace) -> int:
    action_payload = {
        "action": "log.append",
        "project_root": str(project.project_root),
        "actor": args.actor,
        "message": args.message,
    }
    enforce_before_action(project, "log append", action_payload)
    entry, receipt = project.records().append_log(args.message, actor=args.actor)
    after_failures = dispatch_after_action(
        project, {**action_payload, "record_id": receipt.record_id}
    )
    lines = [f"{entry.timestamp} [{entry.actor}] {entry.message}"]
    for failure in after_failures:
        lines.append(f"[warn] {failure.name} ({failure.stage}): {failure.reason}")
    payload = log_entry_to_dict(entry)
    payload["write_record_id"] = receipt.record_id
    if after_failures:
        payload["extension_failures"] = [
            {"name": f.name, "stage": f.stage, "reason": f.reason} for f in after_failures
        ]
    emit_output(lines, payload, as_json=args.json)
    return EXIT_OK
