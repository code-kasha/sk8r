"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Neon
Date: 2026-12-23
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import fnmatch
import os
import tomllib
from pathlib import Path, PurePosixPath
from typing import Any

from sk8r.core.errors import UnsafePathError
from sk8r.core.paths import resolve_project_path, validate_relative_path
from sk8r.guard.baseline import format_leads, verify_committed_file
from sk8r.guard.models import AgentPolicy, GuardDecision


def _same_rel_path(left: str, right: str) -> bool:
    if os.name == "nt":
        return left.casefold() == right.casefold()
    return left == right


def _matches_never_create(rel_path: str, pattern: str) -> bool:
    norm_rel = rel_path.casefold() if os.name == "nt" else rel_path
    norm_pat = pattern.replace("\\", "/")
    norm_pat = norm_pat.casefold() if os.name == "nt" else norm_pat
    if PurePosixPath(norm_rel).match(norm_pat):
        return True
    if fnmatch.fnmatchcase(norm_rel, norm_pat):
        return True
    if norm_pat.startswith("**/") and fnmatch.fnmatchcase(norm_rel, norm_pat[3:]):
        return True
    return False


def _is_active_member(teammates: dict[str, dict[str, Any]], actor: str) -> bool:
    return any(
        member.get("active", True) and actor in (identifier, member.get("model"))
        for identifier, member in teammates.items()
    )


def load_agent_policy(project_root: Path) -> tuple[AgentPolicy | None, GuardDecision | None]:
    root = Path(project_root).resolve(strict=False)
    policy_path = root / "sk8r.toml"
    issue = verify_committed_file(root, policy_path, kind="policy")
    if issue is not None:
        return None, issue

    try:
        config = tomllib.loads(policy_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return None, GuardDecision(
            allowed=False,
            code="invalid_policy",
            reason=f"sk8r.toml could not be parsed: {exc}",
            next_step="Ask the owner to repair sk8r.toml.",
        )

    agents = config.get("agents")
    teammates = config.get("teammates")
    if (
        not isinstance(agents, dict)
        or not isinstance(teammates, dict)
        or not all(isinstance(k, str) and isinstance(v, dict) for k, v in teammates.items())
    ):
        return None, GuardDecision(
            allowed=False,
            code="invalid_policy",
            reason="sk8r.toml is missing valid [agents] and [teammates] tables.",
            next_step="Ask the owner to record [agents] and [teammates] in sk8r.toml.",
        )

    if "lead" in agents and "leads" in agents:
        return None, GuardDecision(
            allowed=False,
            code="invalid_policy",
            reason="sk8r.toml sets both `lead` and `leads` under [agents].",
            next_step="Ask the owner to keep only `lead` or `leads` in sk8r.toml.",
        )

    raw_leads = agents.get("leads", [agents.get("lead")])
    if not isinstance(raw_leads, list) or not raw_leads or not all(
        isinstance(item, str) and item.strip() for item in raw_leads
    ):
        return None, GuardDecision(
            allowed=False,
            code="invalid_policy",
            reason="sk8r.toml does not list any project lead under [agents].",
            next_step="Ask the owner to record the project lead(s) in sk8r.toml.",
        )

    leads = tuple(raw_leads)
    for item in leads:
        if not _is_active_member(teammates, item):
            return None, GuardDecision(
                allowed=False,
                code="invalid_policy",
                reason=f"Project lead `{item}` is not an active entry under [teammates].",
                leads=leads,
                next_step="Ask the owner to add every lead to [teammates] in sk8r.toml.",
            )

    agreement_name = agents.get("agreement", "AGENTS.md")
    if not isinstance(agreement_name, str) or not agreement_name.strip():
        return None, GuardDecision(
            allowed=False,
            code="invalid_policy",
            reason="agents.agreement in sk8r.toml must be a relative file path.",
            leads=leads,
            next_step="Ask the owner to correct agents.agreement in sk8r.toml.",
        )
    try:
        rel_agreement = validate_relative_path(agreement_name)
        agreement_file = resolve_project_path(root, rel_agreement)
    except UnsafePathError:
        return None, GuardDecision(
            allowed=False,
            code="invalid_policy",
            reason="agents.agreement escapes the project root.",
            leads=leads,
            next_step="Ask the owner to set agents.agreement to a relative path inside the repo.",
        )

    agreement_issue = verify_committed_file(root, agreement_file, kind="agreement", leads=leads)
    if agreement_issue is not None:
        return None, agreement_issue

    raw_never = agents.get("never_create", [])
    if not isinstance(raw_never, list) or not all(isinstance(p, str) and p for p in raw_never):
        return None, GuardDecision(
            allowed=False,
            code="invalid_policy",
            reason="agents.never_create must be a list of non-empty path patterns.",
            leads=leads,
            next_step="Ask the owner to fix agents.never_create in sk8r.toml.",
        )

    return (
        AgentPolicy(
            leads=leads,
            agreement=rel_agreement,
            never_create=tuple(raw_never),
            teammates=teammates,
        ),
        None,
    )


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
    if model is not None and not _is_active_member(policy.teammates, model):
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
        try:
            rel_target = validate_relative_path(target_path)
        except UnsafePathError as exc:
            return GuardDecision(
                allowed=False,
                code="forbidden_path",
                reason=str(exc),
                leads=policy.leads,
                next_step="Choose a relative path inside the project root.",
                agreement_path=policy.agreement,
                target_path=target_path,
            )

        if _same_rel_path(rel_target, "sk8r.toml") or _same_rel_path(rel_target, policy.agreement):
            return GuardDecision(
                allowed=False,
                code="protected_path",
                reason=f"{rel_target} is owner-managed and cannot be edited by an agent.",
                leads=policy.leads,
                next_step=f"Prepare a read-only proposal and route it to the owner or {lead_label}.",
                agreement_path=policy.agreement,
                target_path=rel_target,
            )

        for pattern in policy.never_create:
            if _matches_never_create(rel_target, pattern):
                return GuardDecision(
                    allowed=False,
                    code="forbidden_path",
                    reason=f"{rel_target} matches never_create pattern `{pattern}`.",
                    leads=policy.leads,
                    next_step=f"Leave {rel_target} untouched or ask the owner / {lead_label}.",
                    agreement_path=policy.agreement,
                    target_path=rel_target,
                )

    return GuardDecision(
        allowed=True,
        code="ok",
        reason="Agreement and write guard checks passed.",
        leads=policy.leads,
        agreement_path=policy.agreement,
        target_path=rel_target,
    )
