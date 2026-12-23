"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Carbon (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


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
