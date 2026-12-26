"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/context.md
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass
from pathlib import Path

from sk8r.core.records.models import LogEntry, PulseWarning, sanitize_display_text
from sk8r.handoff.models import HandoffSummary

CONTEXT_SCHEMA_VERSION = 1
DEFAULT_LOG_LIMIT = 5
DEFAULT_HANDOFF_LIMIT = 5
DEFAULT_HEALTH_LIMIT = 5
DEFAULT_PULSE_ITEM_LIMIT = 5
DEFAULT_TEAMMATE_LIMIT = 20
DEFAULT_MAX_LINE_CHARS = 160
MAX_SECTION_LIMIT = 50
MAX_TEAMMATE_LIMIT = 100
MIN_LINE_CHARS = 32
MAX_LINE_CHARS = 500
MAX_IDENTIFIER_CHARS = 256
MAX_PLAN_READ_BYTES = 262144
MAX_LOG_READ_BYTES = 65536
CONTEXT_OMISSION_SECTIONS = frozenset(
    {"project", "git", "pulse", "log", "handoffs", "team", "health"}
)
CONTEXT_OMISSION_REASONS = frozenset(
    {"missing", "unavailable", "truncated", "disabled", "redacted", "unverified", "omitted", "error"}
)


@dataclass(frozen=True)
class ContextOptions:
    log_limit: int = DEFAULT_LOG_LIMIT
    handoff_limit: int = DEFAULT_HANDOFF_LIMIT
    health_limit: int = DEFAULT_HEALTH_LIMIT
    pulse_item_limit: int = DEFAULT_PULSE_ITEM_LIMIT
    teammate_limit: int = DEFAULT_TEAMMATE_LIMIT
    max_line_chars: int = DEFAULT_MAX_LINE_CHARS
    include_health: bool = True
    to_actor: str | None = None
    git_timeout_seconds: float = 10.0


@dataclass(frozen=True)
class ContextOmission:
    section: str
    reason: str
    detail: str
    omitted_count: int | None = None


@dataclass(frozen=True)
class ProjectIdentity:
    name: str
    kind: str
    mode: str
    project_root: Path
    config_source: str
    records_branch: str | None
    plan_path: str
    log_path: str
    handoffs_path: str
    share_handoffs: bool


@dataclass(frozen=True)
class GitBrief:
    available: bool
    branch: str | None = None
    head_commit: str | None = None
    is_clean: bool | None = None
    staged_count: int | None = None
    unstaged_count: int | None = None
    untracked_count: int | None = None
    is_worktree: bool | None = None
    error: str | None = None


@dataclass(frozen=True)
class PulseBrief:
    available: bool
    plan_exists: bool | None
    state: str
    in_progress: tuple[str, ...] = ()
    total_in_progress: int = 0
    next_step: str | None = None
    warnings: tuple[PulseWarning, ...] = ()
    truncated: bool = False


@dataclass(frozen=True)
class LogBrief:
    available: bool
    log_exists: bool | None
    entries: tuple[LogEntry, ...] = ()
    has_more: bool = False
    truncated: bool = False


@dataclass(frozen=True)
class HandoffBrief:
    available: bool
    open_count: int | None = None
    items: tuple[HandoffSummary, ...] = ()
    omitted_count: int | None = None
    filtered_to_actor: str | None = None
    share_handoffs: bool = False


@dataclass(frozen=True)
class TeammateBrief:
    identifier: str
    display_name: str
    model: str | None = None
    role: str | None = None
    is_lead: bool = False
    active: bool = True


@dataclass(frozen=True)
class TeamBrief:
    configured: bool
    verified: bool
    leads: tuple[str, ...] = ()
    agreement_path: str | None = None
    teammates: tuple[TeammateBrief, ...] = ()
    total_active: int = 0
    omitted_count: int = 0


@dataclass(frozen=True)
class HealthFindingBrief:
    code: str
    group: str
    summary: str
    path: str | None = None


@dataclass(frozen=True)
class HealthBrief:
    available: bool
    is_healthy: bool | None = None
    broken_count: int | None = None
    tidy_count: int | None = None
    findings: tuple[HealthFindingBrief, ...] = ()
    omitted_count: int | None = None
    checks_run: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProjectContext:
    schema_version: int
    project: ProjectIdentity
    git: GitBrief
    pulse: PulseBrief
    log: LogBrief
    handoffs: HandoffBrief
    team: TeamBrief
    health: HealthBrief
    omissions: tuple[ContextOmission, ...] = ()
    truncated: bool = False


def validate_context_options(options: ContextOptions) -> ContextOptions:
    for name, value, upper in (
        ("log_limit", options.log_limit, MAX_SECTION_LIMIT),
        ("handoff_limit", options.handoff_limit, MAX_SECTION_LIMIT),
        ("health_limit", options.health_limit, MAX_SECTION_LIMIT),
        ("pulse_item_limit", options.pulse_item_limit, MAX_SECTION_LIMIT),
        ("teammate_limit", options.teammate_limit, MAX_TEAMMATE_LIMIT),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0 or value > upper:
            raise ValueError(f"`{name}` must be an integer between 0 and {upper}.")
    if (
        isinstance(options.max_line_chars, bool)
        or not isinstance(options.max_line_chars, int)
        or options.max_line_chars < MIN_LINE_CHARS
        or options.max_line_chars > MAX_LINE_CHARS
    ):
        raise ValueError(
            f"`max_line_chars` must be an integer between {MIN_LINE_CHARS} and {MAX_LINE_CHARS}."
        )
    if (
        isinstance(options.git_timeout_seconds, bool)
        or not isinstance(options.git_timeout_seconds, (int, float))
        or not math.isfinite(options.git_timeout_seconds)
        or options.git_timeout_seconds <= 0
    ):
        raise ValueError("`git_timeout_seconds` must be a finite positive number.")
    to_actor: str | None = None
    if options.to_actor is not None:
        cleaned = sanitize_display_text(options.to_actor).strip()
        if not cleaned:
            raise ValueError("`to_actor` must not be blank.")
        if len(cleaned) > MAX_IDENTIFIER_CHARS:
            raise ValueError(f"`to_actor` must be at most {MAX_IDENTIFIER_CHARS} characters.")
        to_actor = cleaned
    return ContextOptions(
        log_limit=options.log_limit,
        handoff_limit=options.handoff_limit,
        health_limit=options.health_limit,
        pulse_item_limit=options.pulse_item_limit,
        teammate_limit=options.teammate_limit,
        max_line_chars=options.max_line_chars,
        include_health=bool(options.include_health),
        to_actor=to_actor,
        git_timeout_seconds=float(options.git_timeout_seconds),
    )


def clip_text(text: str, max_chars: int) -> tuple[str, bool]:
    single_line = " ".join(text.replace("\r\n", "\n").replace("\r", "\n").splitlines())
    clean = sanitize_display_text(single_line).strip()
    if len(clean) <= max_chars:
        return clean, False
    return clean[: max_chars - 3].rstrip() + "...", True


def bound_identifier(value: str, max_chars: int = MAX_IDENTIFIER_CHARS) -> tuple[str | None, bool]:
    single_line = " ".join(value.replace("\r\n", "\n").replace("\r", "\n").splitlines())
    clean = sanitize_display_text(single_line).strip()
    if not clean:
        return None, False
    if len(clean) <= max_chars:
        return clean, False
    return None, True


def _path_pattern(path: Path) -> str | None:
    parts = path.parts
    segments = [seg for part in parts for seg in re.split(r"[\\/]+", part) if seg]
    if not segments:
        return None
    lead = r"[\\/]+" if parts[0][0] in "\\/" else ""
    return lead + r"[\\/]+".join(re.escape(seg) for seg in segments)


def scrub_paths(
    text: str,
    *,
    project_root: Path,
    state_dir: Path,
    max_chars: int,
) -> str:
    roots: list[tuple[Path, str]] = [(state_dir, "<state>"), (project_root, "<project>")]
    try:
        roots.append((Path.home(), "<home>"))
    except (OSError, RuntimeError):
        pass
    patterns: list[tuple[int, str, str]] = []
    for path, token in roots:
        pat = _path_pattern(path)
        if pat is not None:
            patterns.append((len(str(path)), pat, token))
    patterns.sort(key=lambda item: item[0], reverse=True)
    result = text
    flags = re.IGNORECASE if os.name == "nt" else 0
    for _length, pattern, replacement in patterns:
        result = re.sub(pattern, lambda _m, r=replacement: r, result, flags=flags)
    return clip_text(result, max_chars)[0]
