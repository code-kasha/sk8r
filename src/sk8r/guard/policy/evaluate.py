"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Carbon (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from pathlib import Path

from sk8r.guard.baseline import format_leads
from sk8r.guard.models import GuardDecision
from sk8r.guard.policy.loader import is_active_member, load_agent_policy
from sk8r.guard.policy.paths import evaluate_target_path


def check_guard(
    project_root: Path,
    *,
    model: str | None = None,
    target_path: str | None = None,
) -> GuardDecision:
    policy, issue = load_agent_policy(project_root)
    if issue is not None or policy is None:
        assert issue is not None
        return issue

    lead_label = format_leads(policy.leads)
    if model is not None and not is_active_member(policy.teammates, model):
        return GuardDecision(
            allowed=False,
            code="unlisted_model",
            reason=f"{model} has no active agreement entry in sk8r.toml.",
            leads=policy.leads,
            next_step=f"Stop writing. Send a read-only proposal or draft to {lead_label}.",
            agreement_path=policy.agreement,
            target_path=target_path,
        )

    rel_target: str | None = None
    if target_path is not None:
        rel_target, path_issue = evaluate_target_path(policy, target_path)
        if path_issue is not None:
            return path_issue

    return GuardDecision(
        allowed=True,
        code="ok",
        reason="Agreement and write guard checks passed.",
        leads=policy.leads,
        agreement_path=policy.agreement,
        target_path=rel_target,
    )
