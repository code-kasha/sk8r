"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Carbon (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse
from typing import Any

from sk8r.cli.format import emit_output
from sk8r.cli.models import EXIT_ERROR, EXIT_OK
from sk8r.core.project import Project
from sk8r.guard import GuardDecision, check_guard


def guard_decision_to_dict(decision: GuardDecision) -> dict[str, Any]:
    return {
        "ok": decision.allowed,
        "allowed": decision.allowed,
        "code": decision.code,
        "reason": decision.reason,
        "leads": list(decision.leads),
        "next_step": decision.next_step,
        "agreement_path": decision.agreement_path,
        "target_path": decision.target_path,
    }


def cmd_guard_check(project: Project, args: argparse.Namespace) -> int:
    decision = check_guard(
        project.project_root,
        model=args.model,
        target_path=args.path,
    )
    lines = [
        f"Guard: {'ALLOW' if decision.allowed else 'DENY'} ({decision.code})",
        decision.reason,
    ]
    if decision.leads:
        lines.append(f"Leads: {', '.join(decision.leads)}")
    if decision.next_step:
        lines.append(f"Next: {decision.next_step}")
    emit_output(lines, guard_decision_to_dict(decision), as_json=args.json)
    return EXIT_OK if decision.allowed else EXIT_ERROR
