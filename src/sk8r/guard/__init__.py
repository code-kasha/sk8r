"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Carbon (High), Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sk8r.guard.baseline import verify_committed_file
    from sk8r.guard.commands import check_command
    from sk8r.guard.models import AgentPolicy, GuardDecision
    from sk8r.guard.policy import check_guard, load_agent_policy
    from sk8r.guard.watch import (
        check_rule_changes,
        check_session_rules,
        record_rule_state,
        snapshot_rule_files,
    )

_EXPORTS: dict[str, str] = {
    "AgentPolicy": "sk8r.guard.models",
    "GuardDecision": "sk8r.guard.models",
    "check_command": "sk8r.guard.commands",
    "check_guard": "sk8r.guard.policy",
    "check_rule_changes": "sk8r.guard.watch",
    "check_session_rules": "sk8r.guard.watch",
    "load_agent_policy": "sk8r.guard.policy",
    "record_rule_state": "sk8r.guard.watch",
    "snapshot_rule_files": "sk8r.guard.watch",
    "verify_committed_file": "sk8r.guard.baseline",
}

__all__ = [
    "AgentPolicy",
    "GuardDecision",
    "check_command",
    "check_guard",
    "check_rule_changes",
    "check_session_rules",
    "load_agent_policy",
    "record_rule_state",
    "snapshot_rule_files",
    "verify_committed_file",
]


def __getattr__(name: str) -> object:
    if (module_name := _EXPORTS.get(name)) is not None:
        value = getattr(import_module(module_name), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module 'sk8r.guard' has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
