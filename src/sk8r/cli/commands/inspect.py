"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Gemini 4 Helium, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse

from sk8r import docs as sk8r_docs
from sk8r.cli.format import doctor_report_to_dict, emit_output, status_to_dict
from sk8r.cli.models import EXIT_ERROR, EXIT_OK, CliUsageError
from sk8r.core.project import Project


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
