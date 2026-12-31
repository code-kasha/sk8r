"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Gemini 4 Helium, Claude Opus 5.5
Date: 2026-12-29
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from sk8r import docs as sk8r_docs
from sk8r.cli.format import doctor_report_to_dict, emit_output, status_to_dict
from sk8r.cli.models import EXIT_ERROR, EXIT_OK, CliUsageError
from sk8r.core.project import Project
from sk8r.workspace import WorkspaceStatusReport, inspect_workspace_status


def cmd_doctor(project: Project, args: argparse.Namespace) -> int:
    report = project.doctor.run(quick=args.quick)
    emit_output(report.format_lines(), doctor_report_to_dict(report), as_json=args.json)
    return EXIT_OK if report.is_healthy else EXIT_ERROR


def cmd_status(project: Project, args: argparse.Namespace) -> int:
    repo = project.git()
    branch = repo.current_branch()
    head = repo.head_commit()
    status = repo.status()
    head_short = head[:7] if head else "none"
    branch_label = branch or "detached"
    state_label = "clean" if status.is_clean else "dirty"
    counts = (
        f"staged={len(status.staged)}, "
        f"unstaged={len(status.unstaged)}, "
        f"untracked={len(status.untracked)}"
    )
    lines = [
        f"Git root: {repo.info.root}",
        f"Branch: {branch_label} ({head_short})",
        f"Working tree: {state_label} ({counts})",
    ]
    emit_output(lines, status_to_dict(repo.info, branch, head, status), as_json=args.json)
    return EXIT_OK


def workspace_status_to_dict(report: WorkspaceStatusReport) -> dict[str, Any]:
    return {
        "workspace_id": report.workspace_id,
        "workspace_name": report.workspace_name,
        "host": report.host,
        "root": str(report.root),
        "manifest_path": str(report.manifest_path),
        "projects": [
            {
                "key": p.key,
                "name": p.name,
                "kind": p.kind,
                "state": p.state,
                "path": p.path,
                "exists": p.exists,
                "is_git": p.is_git,
                "branch": p.branch,
                "head_commit": p.head_commit,
                "is_clean": p.is_clean,
                "open_handoffs": p.open_handoffs,
                "note": p.note,
                "is_private": p.is_private,
                "error": p.error,
                "records_mode": p.records_mode,
                "next_step": p.next_step,
                "local_handoffs": p.local_handoffs,
            }
            for p in report.projects
        ],
    }


def format_workspace_status_lines(report: WorkspaceStatusReport) -> list[str]:
    host_part = f" ({report.host})" if report.host else ""
    lines = [
        f"Workspace: {report.workspace_name} [{report.workspace_id}]{host_part}",
        f"Root: {report.root}",
        f"Projects: {len(report.projects)}",
    ]
    for item in report.projects:
        if not item.exists:
            git_part = "missing"
        elif not item.is_git:
            git_part = "no-git"
        else:
            branch_label = item.branch or "detached"
            clean_label = (
                "clean"
                if item.is_clean
                else "dirty"
                if item.is_clean is False
                else "unknown"
            )
            git_part = f"{branch_label} ({clean_label})"
        handoff_part = f" · handoffs={item.open_handoffs}" if item.open_handoffs else ""
        local_part = f" · local handoffs={item.local_handoffs}" if item.local_handoffs else ""
        err_part = f" · error={item.error}" if item.error else ""
        lines.append(
            f"- {item.name} [{item.state}, {item.kind}]: {git_part}{handoff_part}{local_part}{err_part}"
        )
        if item.next_step:
            label = "next (local)" if item.records_mode == "local" else "next"
            lines.append(f"  {label}: {item.next_step}")
    return lines


def cmd_workspace_status(args: argparse.Namespace) -> int:
    ws_root = args.project if args.workspace == "" else Path(args.workspace)
    report = inspect_workspace_status(ws_root)
    emit_output(
        format_workspace_status_lines(report),
        workspace_status_to_dict(report),
        as_json=args.json,
    )
    return EXIT_OK


def cmd_docs_list(args: argparse.Namespace) -> int:
    topics = sk8r_docs.list_topics()
    emit_output(topics, {"topics": list(topics)}, as_json=args.json, sanitize=False)
    return EXIT_OK


def cmd_docs_read(args: argparse.Namespace) -> int:
    try:
        content = sk8r_docs.read(args.topic)
    except ValueError as exc:
        raise CliUsageError(str(exc)) from exc
    emit_output(
        content.splitlines(),
        {"topic": args.topic, "content": content},
        as_json=args.json,
        sanitize=False,
    )
    return EXIT_OK
