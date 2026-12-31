"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Carbon (High), Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-28
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import fnmatch
import os
import unicodedata

from sk8r.core.errors import UnsafePathError
from sk8r.core.paths import validate_relative_path
from sk8r.guard.baseline import format_leads
from sk8r.guard.models import AgentPolicy, GuardDecision


def _normalize_segment(segment: str, *, case_insensitive: bool) -> str:
    composed = unicodedata.normalize("NFC", segment)
    return composed.casefold() if case_insensitive else composed


def _same_rel_path(left: str, right: str) -> bool:
    fold = os.name == "nt"
    return _normalize_segment(left, case_insensitive=fold) == _normalize_segment(right, case_insensitive=fold)


def _match_segments(
    path_parts: tuple[str, ...],
    pat_parts: tuple[str, ...],
    *,
    case_insensitive: bool,
) -> bool:
    pi = 0
    qi = 0
    memo: dict[tuple[int, int], bool] = {}

    def step(i: int, j: int) -> bool:
        key = (i, j)
        if key in memo:
            return memo[key]
        if j == len(pat_parts):
            ans = i == len(path_parts)
        elif pat_parts[j] == "**":
            ans = step(i, j + 1) or (i < len(path_parts) and step(i + 1, j))
        elif i == len(path_parts):
            ans = False
        else:
            p_seg = _normalize_segment(path_parts[i], case_insensitive=case_insensitive)
            q_seg = _normalize_segment(pat_parts[j], case_insensitive=case_insensitive)
            ans = fnmatch.fnmatchcase(p_seg, q_seg) and step(i + 1, j + 1)
        memo[key] = ans
        return ans

    return step(pi, qi)


def matches_glob_pattern(rel_path: str, pattern: str) -> bool:
    path_parts = tuple(rel_path.split("/"))
    pat_parts = tuple(pattern.split("/"))
    return _match_segments(path_parts, pat_parts, case_insensitive=os.name == "nt")


def evaluate_target_path(
    policy: AgentPolicy,
    target_path: str,
) -> tuple[str | None, GuardDecision | None]:
    lead_label = format_leads(policy.leads)
    try:
        rel_target = validate_relative_path(target_path)
        if os.name == "nt" and any(":" in part or part.endswith((" ", ".")) for part in rel_target.split("/")):
            raise UnsafePathError("Use a Windows path without streams, trailing dots or trailing spaces.")
    except UnsafePathError as exc:
        return None, GuardDecision(
            allowed=False,
            code="forbidden_path",
            reason=str(exc),
            leads=policy.leads,
            next_step="Choose a relative path inside the project root.",
            agreement_path=policy.agreement,
            target_path=target_path,
        )

    if _same_rel_path(rel_target, "sk8r.toml") or _same_rel_path(rel_target, policy.agreement):
        return rel_target, GuardDecision(
            allowed=False,
            code="protected_path",
            reason=f"{rel_target} is owner-managed and cannot be edited by an agent.",
            leads=policy.leads,
            next_step=f"Prepare a read-only proposal and route it to the owner or {lead_label}.",
            agreement_path=policy.agreement,
            target_path=rel_target,
        )

    for pattern in policy.never_create:
        if matches_glob_pattern(rel_target, pattern):
            return rel_target, GuardDecision(
                allowed=False,
                code="forbidden_path",
                rule="never_create",
                reason=f"{rel_target} matches never_create pattern `{pattern}`.",
                leads=policy.leads,
                next_step=f"Leave {rel_target} untouched or ask the owner / {lead_label}.",
                agreement_path=policy.agreement,
                target_path=rel_target,
            )

    return rel_target, None
