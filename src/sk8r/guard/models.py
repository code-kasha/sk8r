"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Carbon (High), Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-28
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sk8r.core.settings.validate import _PolicyRepair


@dataclass(frozen=True)
class AgentPolicy:
    leads: tuple[str, ...]
    agreement: str
    never_create: tuple[str, ...]
    teammates: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class GuardDecision:
    allowed: bool
    code: str
    reason: str
    leads: tuple[str, ...] = ()
    next_step: str = ""
    agreement_path: str = ""
    target_path: str | None = None
    rule: str | None = None
    repair: _PolicyRepair | None = None

    def policy_step(self) -> str:
        hint = self.repair.value if isinstance(self.repair, _PolicyRepair) else "Check TOML syntax and agent settings."
        return f"Owner: {hint} Commit the corrected sk8r.toml."
