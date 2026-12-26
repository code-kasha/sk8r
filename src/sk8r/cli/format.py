"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-27
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Sequence
from typing import Any, TextIO

from sk8r.core.doctor.models import DoctorReport
from sk8r.core.git.models import RepoInfo, RepoStatus
from sk8r.core.records.models import LogEntry, PulseState, sanitize_display_text
from sk8r.core.setup.models import PlannedAction, SetupPlan, SetupResult
from sk8r.core.undo.models import DamagedRecord, UndoPlan, UndoRecord, UndoResult


def _write_text(stream: TextIO, text: str) -> None:
    try:
        stream.write(text)
    except UnicodeEncodeError:
        encoding = getattr(stream, "encoding", None) or "ascii"
        safe = text.encode(encoding, errors="replace").decode(encoding, errors="replace")
        stream.write(safe)


def emit_output(
    lines: Sequence[str],
    payload: dict[str, Any],
    *,
    as_json: bool,
    sanitize: bool = True,
    stream: TextIO | None = None,
) -> None:
    target = sys.stdout if stream is None else stream
    if as_json:
        _write_text(
            target,
            json.dumps(payload, indent=2, ensure_ascii=True, allow_nan=False) + "\n",
        )
    else:
        out_lines = sanitize_lines(lines) if sanitize else lines
        for line in out_lines:
            _write_text(target, line + "\n")


def emit_error(
    message: str,
    *,
    code: str,
    as_json: bool,
    message_id: str | None = None,
    stream: TextIO | None = None,
) -> None:
    target = sys.stderr if stream is None else stream
    safe = sanitize_display_text(message)
    if as_json:
        payload: dict[str, Any] = {"ok": False, "error": code, "message": safe}
        if message_id is not None:
            payload["message_id"] = message_id
        _write_text(
            target,
            json.dumps(payload, indent=2, ensure_ascii=True, allow_nan=False) + "\n",
        )
    else:
        _write_text(target, safe + "\n")


def sanitize_lines(lines: Sequence[str]) -> list[str]:
    return [sanitize_display_text(line) for line in lines]


def action_to_dict(action: PlannedAction, plan: SetupPlan) -> dict[str, Any]:
    dest = plan.destination_for(action)
    return {
        "step_id": action.step_id,
        "owner": action.owner,
        "description": action.description,
        "kind": action.kind,
        "destination": str(dest) if dest is not None else None,
        "local_state": action.local_state,
        "changes": list(action.changes),
    }


def setup_plan_to_dict(plan: SetupPlan) -> dict[str, Any]:
    return {
        "project_root": str(plan.context.project_root),
        "state_dir": str(plan.context.state_dir),
        "mode": plan.context.mode,
        "guard_choice": plan.guard_choice,
        "is_empty": plan.is_empty,
        "plan_digest": plan.plan_digest,
        "allow_external_writes": plan.allow_external_writes,
        "actions": [action_to_dict(a, plan) for a in plan.actions],
        "skipped": [action_to_dict(a, plan) for a in plan.skipped],
        "failures": [
            {"step_id": f.step_id, "owner": f.owner, "reason": f.reason}
            for f in plan.failures
        ],
    }


def setup_result_to_dict(result: SetupResult, plan: SetupPlan) -> dict[str, Any]:
    return {
        "ok": not result.cancelled and not plan.failures,
        "cancelled": result.cancelled,
        "dry_run": result.dry_run,
        "message": result.message,
        "plan_digest": plan.plan_digest,
        "applied_count": len(result.applied),
        "applied": [action_to_dict(a, plan) for a in result.applied],
        "skipped_count": len(result.skipped),
        "failures": [
            {"step_id": f.step_id, "owner": f.owner, "reason": f.reason}
            for f in plan.failures
        ],
    }


def doctor_report_to_dict(report: DoctorReport) -> dict[str, Any]:
    return {
        "project_root": str(report.project_root),
        "state_dir": str(report.state_dir),
        "quick": report.quick,
        "is_healthy": report.is_healthy,
        "broken_count": len(report.broken),
        "tidy_count": len(report.tidy),
        "checks_run": list(report.checks_run),
        "findings": [
            {
                "code": f.code,
                "group": f.group,
                "title": f.title,
                "summary": f.summary,
                "path": f.path,
                "fix_hint": f.fix_hint,
                "owner": f.owner,
            }
            for f in report.findings
        ],
        "notes": [{"code": note.code, "text": note.text} for note in report.notes],
        "hook_states": [
            {
                "name": h.name,
                "state": h.state,
                "detail": h.detail,
                "path": str(h.path) if h.path is not None else None,
            }
            for h in report.hook_states
        ],
    }


def status_to_dict(
    info: RepoInfo,
    branch: str | None,
    head: str | None,
    status: RepoStatus,
) -> dict[str, Any]:
    return {
        "root": str(info.root),
        "git_dir": str(info.git_dir),
        "is_worktree": info.is_worktree,
        "branch": branch,
        "head": head,
        "is_clean": status.is_clean,
        "staged": list(status.staged),
        "unstaged": list(status.unstaged),
        "untracked": list(status.untracked),
    }


def pulse_to_dict(pulse: PulseState) -> dict[str, Any]:
    return {
        "found": pulse.found,
        "state": pulse.state,
        "in_progress": list(pulse.in_progress),
        "next_step": pulse.next_step,
        "can_commit": pulse.can_commit,
        "warnings": [{"code": w.code, "message": w.message} for w in pulse.warnings],
        "visible_warnings": [
            {"code": w.code, "message": w.message} for w in pulse.visible_warnings
        ],
    }


def log_entry_to_dict(entry: LogEntry) -> dict[str, Any]:
    return {
        "record_id": entry.record_id,
        "timestamp": entry.timestamp,
        "actor": entry.actor,
        "message": entry.message,
    }


def undo_record_to_dict(record: UndoRecord) -> dict[str, Any]:
    return {
        "record_id": record.record_id,
        "sequence_ns": record.sequence_ns,
        "relative_path": record.relative_path,
        "kind": record.kind,
        "command": record.command,
        "committed": record.committed,
    }


def damaged_record_to_dict(damaged: DamagedRecord) -> dict[str, Any]:
    return {
        "line_number": damaged.line_number,
        "reason": damaged.reason,
        "relative_path": damaged.relative_path,
    }


def undo_plan_digest(plan: UndoPlan) -> str:
    canonical = {
        "history_digest": plan.history_digest,
        "items": [
            {
                "record_id": item.record.record_id,
                "relative_path": item.record.relative_path,
                "kind": item.record.kind,
                "will_undo": item.will_undo,
                "reason": item.reason,
            }
            for item in plan.items
        ],
        "damaged": [damaged_record_to_dict(d) for d in plan.damaged],
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def undo_plan_to_dict(plan: UndoPlan) -> dict[str, Any]:
    return {
        "is_empty": plan.is_empty,
        "actionable_count": plan.actionable_count,
        "older_count": plan.older_count,
        "plan_digest": undo_plan_digest(plan),
        "history_digest": plan.history_digest,
        "items": [
            {
                "record": undo_record_to_dict(item.record),
                "will_undo": item.will_undo,
                "reason": item.reason,
            }
            for item in plan.items
        ],
        "damaged": [damaged_record_to_dict(d) for d in plan.damaged],
    }


def undo_result_to_dict(result: UndoResult, *, dry_run: bool = False) -> dict[str, Any]:
    return {
        "ok": not result.cancelled,
        "cancelled": result.cancelled,
        "dry_run": dry_run,
        "message": result.message,
        "undone_count": result.undone_count,
        "left_count": result.left_count,
        "outcomes": [
            {
                "record_id": o.record.record_id,
                "relative_path": o.record.relative_path,
                "undone": o.undone,
                "reason": o.reason,
                "kept_path": str(o.kept_path) if o.kept_path else None,
            }
            for o in result.outcomes
        ],
        "damaged": [damaged_record_to_dict(d) for d in result.damaged],
    }
