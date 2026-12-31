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
from sk8r.core.paths import resolve_project_path
from sk8r.core.settings.validate import _is_active_member, _policy_repair, _PolicyRepair
from sk8r.guard.baseline import (
    compare_with_commit,
    locate_project_file,
    read_committed_files,
    read_project_file,
)
from sk8r.guard.models import AgentPolicy, GuardDecision


def is_active_member(teammates: dict[str, dict[str, Any]], actor: str) -> bool:
    return _is_active_member(teammates, actor)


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
    except (ValueError, RecursionError):
        return None, _invalid(_PolicyRepair.SYNTAX)

    repair = _policy_repair(config)
    if repair is not None:
        return None, _invalid(repair)

    agents = config["agents"]
    teammates = config["teammates"]
    leads = tuple(agents.get("leads", [agents.get("lead")]))
    rel_agreement = agents.get("agreement", "AGENTS.md")
    try:
        agreement_file = resolve_project_path(root, rel_agreement)
    except UnsafePathError:
        return None, _invalid(_PolicyRepair.AGREEMENT)

    agreement, agreement_issue = read_project_file(root, agreement_file, kind="agreement", leads=leads)
    if agreement is not None:
        agreement_issue = compare_with_commit(agreement, committed, kind="agreement", leads=leads)
    if agreement_issue is not None:
        return None, agreement_issue

    return AgentPolicy(leads, rel_agreement, tuple(agents.get("never_create", [])), teammates), None


def _invalid(repair: _PolicyRepair) -> GuardDecision:
    return GuardDecision(False, "invalid_policy", "Invalid sk8r.toml.", repair=repair, next_step=repair.value)
