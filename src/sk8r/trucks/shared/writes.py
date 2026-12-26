"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: Gemini Helium (High), Grok 4.5
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sk8r.core.errors import UnsafePathError
from sk8r.trucks.shared.protected_files import is_guard_file, is_same_file
from sk8r.trucks.shared.targets import WriteTarget, assert_single_regular_file

if TYPE_CHECKING:
    from sk8r.guard.models import AgentPolicy


@dataclass(frozen=True)
class ModelClaim:
    names: tuple[str, ...]
    missing_hint: tuple[str, str]
    is_auto: bool = False


@dataclass(frozen=True)
class Refusal:
    reason: str
    next_step: str | None = None

    def text(self) -> str:
        return " ".join(part.strip() for part in (self.reason, self.next_step) if part and part.strip())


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
    if claim.is_auto:
        return None
    if not claim.names:
        return Refusal(*claim.missing_hint)
    if _is_teammate(policy, claim):
        return None
    return Refusal(
        f"{claim.names[0]} has no active agreement entry in sk8r.toml.",
        f"Stop writing. Send a read-only proposal or draft to {sys.modules[__name__].format_leads(policy.leads)}.",
    )


def _refuse_path(policy: AgentPolicy, target: WriteTarget, own_files: tuple[str, ...]) -> Refusal | None:
    _, issue = sys.modules[__name__].evaluate_target_path(policy, target.relative_path)
    if issue is not None:
        return Refusal(issue.reason, issue.next_step)
    for protected in ("sk8r.toml", policy.agreement):
        same_name = target.relative_path.casefold() == protected.casefold()
        if same_name or is_same_file(target.path, target.root, protected):
            return Refusal(f"{target.relative_path} is the owner-managed {protected}.")
    if is_guard_file(target.root, target.relative_path, own_files):
        return Refusal(
            f"{target.relative_path} can switch off a sk8r guard, so agents cannot edit it.",
            "Show the user the change and ask them to make it.",
        )
    try:
        assert_single_regular_file(target.path)
    except UnsafePathError as exc:
        return Refusal(str(exc), "Ask the user to replace it with a separate copy.")
    return None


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
                return Refusal(issue.reason, issue.next_step)
            policies[target.root] = policy
        refusal = _refuse_model(policy, claim) or _refuse_path(policy, target, own_files)
        if refusal is not None:
            return refusal
    return None


def __getattr__(name: str) -> Any:
    if name == "format_leads":
        from sk8r.guard.baseline import format_leads

        globals()[name] = format_leads
        return format_leads
    if name == "load_agent_policy":
        from sk8r.guard.policy.loader import load_agent_policy

        globals()[name] = load_agent_policy
        return load_agent_policy
    if name == "evaluate_target_path":
        from sk8r.guard.policy.paths import evaluate_target_path

        globals()[name] = evaluate_target_path
        return evaluate_target_path
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
