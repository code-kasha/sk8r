"""
Written by: Claude Opus 5.6, Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Grok 4.5, Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sk8r.core.errors import UnsafePathError
from sk8r.trucks.shared.explanations import Refusal, canonical_summary, from_decision, safe_target
from sk8r.trucks.shared.protected_files import is_guard_file, is_same_file
from sk8r.trucks.shared.targets import WriteTarget, assert_single_regular_file

if TYPE_CHECKING:
    from sk8r.guard.models import AgentPolicy


@dataclass(frozen=True)
class ModelClaim:
    names: tuple[str, ...]
    missing_hint: tuple[str, str] | None = None
    is_auto: bool = False


def _is_teammate(policy: AgentPolicy, claim: ModelClaim) -> bool:
    says_provider = any("/" in name for name in claim.names)
    for key, member in policy.teammates.items():
        if not member.get("active", True):
            continue
        model = member.get("model")
        accepted = {model.strip()} if isinstance(model, str) and model.strip() else set()
        wants_provider = any("/" in name for name in accepted)
        if not (says_provider and wants_provider):
            accepted.add(key)
        if any(name.strip() and name in accepted for name in claim.names):
            return True
    return False


def _refuse_model(policy: AgentPolicy, claim: ModelClaim) -> Refusal | None:
    if claim.is_auto is True:
        return None
    if not claim.names:
        return Refusal(canonical_summary("guard.missing_model"), message_id="guard.missing_model")
    if _is_teammate(policy, claim):
        return None
    return Refusal(canonical_summary("guard.unlisted_model"), message_id="guard.unlisted_model")


def _refuse_path(policy: AgentPolicy, target: WriteTarget, own_files: tuple[str, ...]) -> Refusal | None:
    _, issue = sys.modules[__name__].evaluate_target_path(policy, target.relative_path)
    if issue is not None:
        return from_decision(issue)
    for protected in ("sk8r.toml", policy.agreement):
        same_name = target.relative_path.casefold() == protected.casefold()
        if same_name or is_same_file(target.path, target.root, protected):
            return Refusal(canonical_summary("guard.protected_path"), message_id="guard.protected_path")
    if is_guard_file(target.root, target.relative_path, own_files):
        return Refusal(canonical_summary("guard.protected_guard_file"), message_id="guard.protected_guard_file")
    try:
        assert_single_regular_file(target.path)
    except UnsafePathError:
        return Refusal("Expected a regular file without hard links.", "Ask the owner to provide a separate copy.", message_id="guard.unsafe_target")
    return None


def _display_target(policy: AgentPolicy | None, target: WriteTarget) -> str | None:
    from sk8r.guard.policy.paths import matches_glob_pattern

    name = safe_target(target.relative_path)
    if not name or "/" not in name:
        return name
    if policy is None or any(matches_glob_pattern(target.relative_path, pattern) for pattern in policy.never_create):
        return None
    return name


def refuse_writes(
    targets: Iterable[WriteTarget], claim: ModelClaim, *, own_files: tuple[str, ...] = ()
) -> Refusal | None:
    load_policy = sys.modules[__name__].load_agent_policy
    policies: dict[Path, AgentPolicy] = {}
    for target in targets:
        policy = policies.get(target.root)
        if policy is None:
            policy, issue = load_policy(target.root)
            if policy is None:
                assert issue is not None
                return replace(from_decision(issue), target=_display_target(None, target))
            policies[target.root] = policy
        refusal = _refuse_model(policy, claim) or _refuse_path(policy, target, own_files)
        if refusal is not None:
            return replace(refusal, target=_display_target(policy, target))
    return None


def __getattr__(name: str) -> Any:
    if name == "load_agent_policy":
        from sk8r.guard.policy.loader import load_agent_policy

        globals()[name] = load_agent_policy
        return load_agent_policy
    if name == "evaluate_target_path":
        from sk8r.guard.policy.paths import evaluate_target_path

        globals()[name] = evaluate_target_path
        return evaluate_target_path
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
