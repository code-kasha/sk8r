"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/context.md
"""

from __future__ import annotations

import stat
import tomllib
from pathlib import Path
from typing import Any

from sk8r.context.models import (
    MAX_IDENTIFIER_CHARS,
    ContextOmission,
    ContextOptions,
    TeamBrief,
    TeammateBrief,
    bound_identifier,
    clip_text,
)
from sk8r.core.doctor.private_names import PrivacyRules, is_private_project_path
from sk8r.core.errors import Sk8rError, UnsafePathError
from sk8r.core.paths import inspect_link_state, validate_relative_path
from sk8r.core.project import Project
from sk8r.guard.policy.loader import load_agent_policy

_MAX_CONFIG_BYTES = 65536


def _select_safe_config_path(project: Project) -> Path | None:
    project_cfg, local_cfg = project.project_root / "sk8r.toml", project.state_dir / "sk8r.toml"
    for candidate in (local_cfg, project_cfg) if project.local_mode else (project_cfg, local_cfg):
        try:
            if inspect_link_state(candidate):
                return None
            if candidate.exists():
                return candidate
        except (Sk8rError, OSError):
            return None
    return None


def _read_unverified_config(config_path: Path | None) -> dict[str, Any] | None:
    if config_path is None:
        return None
    try:
        if inspect_link_state(config_path) or not config_path.exists() or not stat.S_ISREG(config_path.lstat().st_mode):
            return None
        with config_path.open("rb") as handle:
            raw = handle.read(_MAX_CONFIG_BYTES + 1)
    except (Sk8rError, OSError):
        return None
    if len(raw) > _MAX_CONFIG_BYTES:
        return None
    try:
        parsed = tomllib.loads(raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _validate_agreement_path(
    project: Project, raw_agreement: str | None, rules: PrivacyRules | None
) -> tuple[str | None, str]:
    if not raw_agreement or not raw_agreement.strip():
        return None, "empty"
    try:
        rel = validate_relative_path(raw_agreement, allow_git_dir=False)
    except UnsafePathError:
        return None, "redacted"
    base = project.state_dir if project.local_mode else project.project_root
    if is_private_project_path(base, rel, rules=rules, allow_git_dir=project.local_mode):
        return None, "redacted"
    bounded, omitted = bound_identifier(rel, MAX_IDENTIFIER_CHARS)
    return (None, "truncated") if (omitted or bounded is None) else (bounded, "ok")


def _add_omission(
    omissions: list[ContextOmission], reason: str, detail: str, *, omitted_count: int | None = None
) -> None:
    omissions.append(ContextOmission("team", reason, detail, omitted_count=omitted_count))


def _emit_team_omissions(
    omissions: list[ContextOmission],
    *,
    shown_leads: int, total_leads: int, omitted_leads: int,
    shown_members: int, total_active: int, omitted_active: int,
    ambiguous_count: int, inactive_count: int,
    any_clipped: bool, any_id_omitted: bool, max_line_chars: int,
) -> None:
    if omitted_leads > 0:
        _add_omission(omissions, "truncated", f"Showing {shown_leads} of {total_leads} project leads.", omitted_count=omitted_leads)
    if omitted_active > 0:
        _add_omission(omissions, "truncated", f"Showing {shown_members} of {total_active} active teammates.", omitted_count=omitted_active)
    if ambiguous_count > 0:
        _add_omission(omissions, "omitted", f"{ambiguous_count} ambiguous duplicate teammate identifiers omitted.", omitted_count=ambiguous_count)
    if any_clipped:
        _add_omission(omissions, "truncated", f"Teammate text clipped to {max_line_chars} characters.")
    if any_id_omitted:
        _add_omission(omissions, "truncated", f"Oversized team identifier fields omitted (>{MAX_IDENTIFIER_CHARS} chars).")
    if inactive_count > 0:
        _add_omission(omissions, "omitted", f"{inactive_count} inactive teammate entries omitted.", omitted_count=inactive_count)


def _extract_raw_leads(agents_tbl: dict[str, Any]) -> tuple[str, ...]:
    raw_leads = agents_tbl.get("leads")
    if isinstance(raw_leads, list):
        return tuple(item for item in raw_leads if isinstance(item, str) and item.strip())
    single = agents_tbl.get("lead")
    return (single,) if isinstance(single, str) and single.strip() else ()


def _build_team_brief(
    *,
    project: Project,
    raw_leads: tuple[str, ...],
    agreement_path: str | None,
    raw_teammates: dict[str, dict[str, Any]],
    verified: bool,
    rules: PrivacyRules | None,
    options: ContextOptions,
    omissions: list[ContextOmission],
    agreement_already_redacted: bool = False,
) -> TeamBrief:
    raw_lead_set = set(raw_leads)
    valid_leads: list[str] = []
    oversized_leads = 0
    for lead in raw_leads:
        bounded, omitted = bound_identifier(lead, MAX_IDENTIFIER_CHARS)
        if omitted or bounded is None:
            oversized_leads += 1
        else:
            valid_leads.append(bounded)
    shown_leads = tuple(valid_leads[: options.teammate_limit])
    omitted_leads = max(0, len(valid_leads) - len(shown_leads)) + oversized_leads

    candidates: list[tuple[str, TeammateBrief]] = []
    id_counts: dict[str, int] = {}
    inactive_count = 0
    oversized_ids = 0
    any_clipped = False
    any_id_omitted = False

    for identifier, entry in raw_teammates.items():
        if not isinstance(identifier, str) or not isinstance(entry, dict):
            continue
        if not bool(entry.get("active", True)):
            inactive_count += 1
            continue
        clean_id, id_omitted = bound_identifier(identifier, MAX_IDENTIFIER_CHARS)
        if id_omitted or clean_id is None:
            oversized_ids += 1
            continue

        raw_display = entry.get("display_name")
        display_text = raw_display if isinstance(raw_display, str) and raw_display.strip() else clean_id
        display_name, disp_clipped = clip_text(display_text, options.max_line_chars)
        any_clipped = any_clipped or disp_clipped

        raw_model = entry.get("model")
        model: str | None = None
        if isinstance(raw_model, str) and raw_model.strip():
            model, model_omitted = bound_identifier(raw_model, MAX_IDENTIFIER_CHARS)
            any_id_omitted = any_id_omitted or model_omitted

        raw_role = entry.get("role")
        role: str | None = None
        if isinstance(raw_role, str) and raw_role.strip():
            role, role_clipped = clip_text(raw_role, options.max_line_chars)
            any_clipped = any_clipped or role_clipped

        is_lead = identifier in raw_lead_set or (
            isinstance(raw_model, str) and raw_model in raw_lead_set
        )
        member = TeammateBrief(
            identifier=clean_id,
            display_name=display_name,
            model=model,
            role=role,
            is_lead=is_lead,
            active=True,
        )
        id_counts[clean_id] = id_counts.get(clean_id, 0) + 1
        candidates.append((clean_id, member))

    ambiguous_ids = {cid for cid, count in id_counts.items() if count > 1}
    active_members = [member for cid, member in candidates if cid not in ambiguous_ids]
    ambiguous_count = len(candidates) - len(active_members)

    shown = tuple(active_members[: options.teammate_limit])
    omitted_active = max(0, len(active_members) - len(shown)) + oversized_ids
    total_active = len(active_members) + oversized_ids + ambiguous_count

    safe_agreement, agreement_status = _validate_agreement_path(project, agreement_path, rules)
    if agreement_status == "truncated":
        any_id_omitted = True
    elif agreement_status == "redacted" and not agreement_already_redacted:
        _add_omission(omissions, "redacted", "Refused unsafe or private agreement path configured in sk8r.toml.")

    _emit_team_omissions(
        omissions,
        shown_leads=len(shown_leads),
        total_leads=len(raw_leads),
        omitted_leads=omitted_leads,
        shown_members=len(shown),
        total_active=total_active,
        omitted_active=omitted_active,
        ambiguous_count=ambiguous_count,
        inactive_count=inactive_count,
        any_clipped=any_clipped,
        any_id_omitted=any_id_omitted,
        max_line_chars=options.max_line_chars,
    )
    return TeamBrief(
        configured=True, verified=verified, leads=shown_leads, agreement_path=safe_agreement,
        teammates=shown, total_active=total_active, omitted_count=omitted_active + ambiguous_count,
    )


def collect_team(
    project: Project,
    options: ContextOptions,
    omissions: list[ContextOmission],
    *,
    rules: PrivacyRules | None = None,
) -> TeamBrief:
    cfg_path = _select_safe_config_path(project)
    config = _read_unverified_config(cfg_path)
    raw_agents = config.get("agents") if isinstance(config, dict) else None
    configured_agreement: str | None = None
    agreement_invalid_type = False
    if isinstance(raw_agents, dict) and "agreement" in raw_agents:
        if isinstance(raw_agents["agreement"], str):
            configured_agreement = raw_agents["agreement"]
        else:
            agreement_invalid_type = True

    agreement_redacted = False
    decision_code: str | None = None
    if not project.local_mode:
        if config is None:
            decision_code = "config_unreadable_or_oversized" if cfg_path is not None else "missing_config"
            if cfg_path is not None:
                _add_omission(omissions, "unverified", "Skipped policy verification because sk8r.toml could not be safely pre-validated.")
        elif agreement_invalid_type:
            agreement_redacted = True
            decision_code = "private_agreement_refused"
            _add_omission(omissions, "redacted", "Refused unsafe or non-string agreement path configured in sk8r.toml.")
        elif isinstance(raw_agents, dict):
            pre_agreement = configured_agreement if configured_agreement is not None else "AGENTS.md"
            _, pre_status = _validate_agreement_path(project, pre_agreement, rules)
            if pre_status == "ok":
                policy, decision = load_agent_policy(project.project_root)
                if policy is not None:
                    return _build_team_brief(
                        project=project, raw_leads=tuple(policy.leads), agreement_path=policy.agreement,
                        raw_teammates=policy.teammates, verified=True, rules=rules,
                        options=options, omissions=omissions,
                    )
                decision_code = decision.code if decision is not None else "unverified"
            else:
                agreement_redacted = pre_status == "redacted"
                decision_code = "private_agreement_refused"
                _add_omission(
                    omissions,
                    "redacted" if agreement_redacted else "truncated",
                    "Refused to verify private, unsafe, or oversized agreement path configured in sk8r.toml.",
                )
        else:
            decision_code = "invalid_policy"

    raw_teammates = config.get("teammates") if isinstance(config, dict) else None
    if (
        not isinstance(raw_teammates, dict)
        or not raw_teammates
        or not all(isinstance(k, str) and isinstance(v, dict) for k, v in raw_teammates.items())
    ):
        _add_omission(omissions, "missing", "No [teammates] table configured in sk8r.toml.")
        return TeamBrief(configured=False, verified=False)

    raw_leads = _extract_raw_leads(raw_agents) if isinstance(raw_agents, dict) else ()
    reason_note = (
        "Local mode skips committed Git policy verification."
        if project.local_mode
        else f"Teammates read from sk8r.toml without Git HEAD verification ({decision_code})."
    )
    _add_omission(omissions, "unverified", reason_note)
    return _build_team_brief(
        project=project, raw_leads=raw_leads, agreement_path=configured_agreement,
        raw_teammates=raw_teammates, verified=False, rules=rules,
        options=options, omissions=omissions, agreement_already_redacted=agreement_redacted,
    )
