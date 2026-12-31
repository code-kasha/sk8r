"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Carbon (High)
Date: 2026-12-31
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse
import re
from typing import Any

from sk8r.cli.format import emit_output
from sk8r.cli.models import EXIT_ERROR, EXIT_OK
from sk8r.core.messages import MessageCatalogue
from sk8r.core.project import Project
from sk8r.guard import GuardDecision, check_guard

_DRIFT = "The owner checks staged changes with `git diff --cached` and unstaged changes with `git diff`."
_RECOVERY = {
    "unlisted_model": "Only the owner can add it.",
    "protected_path": "The owner makes the change and commits it.",
    "never_create": "The owner can write it or change the rule.",
    "unsafe_target": "Use a relative path inside the project.",
    "missing_policy": "The owner restores and commits sk8r.toml.",
    "missing_agreement": "The owner restores and commits the agreement.",
    "no_git_baseline": "The owner runs `sk8r doctor` and checks that both files are committed.",
    "tampered_policy": _DRIFT,
    "tampered_agreement": _DRIFT,
    "invalid_policy": "The owner checks the syntax, agent settings and teammate entries in sk8r.toml.",
    "denied": "Ask the owner to review the request.",
}


def guard_decision_to_dict(decision: GuardDecision) -> dict[str, Any]:
    target = decision.target_path
    if decision.allowed:
        reason, step = "Agreement and write guard checks passed.", ""
    else:
        key = decision.code
        if key == "forbidden_path":
            key = "never_create" if decision.rule == "never_create" else "unsafe_target"
        if key not in _RECOVERY:
            key = "denied"
        reason = MessageCatalogue().render_for_log(f"guard.{key}")
        step = decision.policy_step() if key == "invalid_policy" else _RECOVERY[key]
        if key != "never_create" or not target or not re.fullmatch(r"[\w.-]+(?: [\w.-]+)*", target):
            target = None
    return {
        "ok": decision.allowed,
        "allowed": decision.allowed,
        "code": decision.code,
        "reason": reason,
        "leads": [],
        "next_step": step,
        "agreement_path": None,
        "target_path": target,
    }


def cmd_guard_check(project: Project, args: argparse.Namespace) -> int:
    decision = check_guard(
        project.project_root,
        model=args.model,
        target_path=args.path,
    )
    result = guard_decision_to_dict(decision)
    lines = [
        f"Guard: {'ALLOW' if decision.allowed else 'DENY'} ({decision.code})",
        result["reason"],
    ]
    if not decision.allowed and result["target_path"]:
        lines.append(f"File: {result['target_path']}")
    if result["next_step"]:
        lines.append(f"Next: {result['next_step']}")
    emit_output(lines, result, as_json=args.json)
    return EXIT_OK if decision.allowed else EXIT_ERROR
