"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Carbon (High), GPT-6.3 Astra, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from sk8r.core.errors import UnsafePathError
from sk8r.core.paths import resolve_project_path, validate_glob_pattern, validate_relative_path
from sk8r.guard.baseline import (
    compare_with_commit,
    locate_project_file,
    read_committed_files,
    read_project_file,
)
from sk8r.guard.models import AgentPolicy, GuardDecision


def is_active_member(teammates: dict[str, dict[str, Any]], actor: str) -> bool:
    return any(
        member.get("active", True) and actor in (identifier, member.get("model"))
        for identifier, member in teammates.items()
    )


def _parse_policy(data: bytes) -> dict[str, Any]:
    return tomllib.loads(data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n"))


def _named_agreement(root: Path, policy: bytes | None) -> list[str]:
    try:
        agents = _parse_policy(policy or b"").get("agents")
        name = agents.get("agreement", "AGENTS.md") if isinstance(agents, dict) else None
        if not isinstance(name, str):
            return []
        relative, _ = locate_project_file(root, resolve_project_path(root, name), kind="agreement")
    except (OSError, ValueError, RecursionError, UnsafePathError):
        return []
    return [relative] if relative is not None else []


def load_agent_policy(project_root: Path) -> tuple[AgentPolicy | None, GuardDecision | None]:
    root = Path(project_root).resolve(strict=False)
    policy_file, issue = read_project_file(root, root / "sk8r.toml", kind="policy")
    if policy_file is None:
        return None, issue
    committed = read_committed_files(root, [policy_file.relative_path, *_named_agreement(root, policy_file.data)])
    issue = compare_with_commit(policy_file, committed, kind="policy")
    if issue is not None or policy_file.data is None:
        return None, issue

    try:
        config = _parse_policy(policy_file.data)
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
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
        if not is_active_member(teammates, item):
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

    agreement, agreement_issue = read_project_file(root, agreement_file, kind="agreement", leads=leads)
    if agreement is not None:
        agreement_issue = compare_with_commit(agreement, committed, kind="agreement", leads=leads)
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
    validated_never: list[str] = []
    for raw_pattern in raw_never:
        try:
            validated_never.append(validate_glob_pattern(raw_pattern))
        except UnsafePathError:
            return None, GuardDecision(
                allowed=False,
                code="invalid_policy",
                reason=f"agents.never_create contains invalid pattern `{raw_pattern}`.",
                leads=leads,
                next_step="Ask the owner to use forward-slash relative patterns in agents.never_create.",
            )

    return (
        AgentPolicy(
            leads=leads,
            agreement=rel_agreement,
            never_create=tuple(validated_never),
            teammates=teammates,
        ),
        None,
    )
