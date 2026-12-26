"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/context.md
"""

from __future__ import annotations

import stat
from pathlib import Path

from sk8r.context.models import (
    MAX_IDENTIFIER_CHARS,
    MAX_LOG_READ_BYTES,
    MAX_PLAN_READ_BYTES,
    ContextOmission,
    ContextOptions,
    LogBrief,
    PulseBrief,
    bound_identifier,
    clip_text,
    scrub_paths,
)
from sk8r.core.doctor.private_names import PrivacyRules, is_private_project_path
from sk8r.core.errors import Sk8rError
from sk8r.core.paths import resolve_project_path
from sk8r.core.project import Project
from sk8r.core.records.models import LogEntry, PulseWarning, sanitize_display_text
from sk8r.core.records.pulse_format import (
    collect_pulse_warnings,
    is_utf8_text,
    parse_pulse_block,
    parse_task_statuses,
)
from sk8r.core.records.read_log import read_log_tail_bounded


def _add_omission(
    omissions: list[ContextOmission],
    section: str,
    reason: str,
    detail: str,
    *,
    omitted_count: int | None = None,
) -> None:
    omissions.append(
        ContextOmission(section=section, reason=reason, detail=detail, omitted_count=omitted_count)
    )


def _scrub(project: Project, text: str, max_chars: int) -> str:
    return scrub_paths(
        text,
        project_root=project.project_root,
        state_dir=project.state_dir,
        max_chars=max_chars,
    )


def _safe_path_label(rel_path: str, *, section: str) -> str:
    bounded, omitted = bound_identifier(rel_path, MAX_IDENTIFIER_CHARS)
    if omitted or bounded is None:
        return f"configured {section} path"
    return f"`{bounded}`"


def _resolve_readable_record(
    project: Project,
    rel_path: str,
    *,
    section: str,
    rules: PrivacyRules | None,
    options: ContextOptions,
    omissions: list[ContextOmission],
) -> tuple[Path | None, str]:
    base = project.state_dir if project.local_mode else project.project_root
    if is_private_project_path(base, rel_path, rules=rules, allow_git_dir=project.local_mode):
        _add_omission(
            omissions,
            section,
            "redacted",
            f"Refused to read private-looking path configured for {section}.",
        )
        return None, "redacted"
    try:
        target = resolve_project_path(
            base, rel_path, allow_git_dir=project.local_mode, check_target_symlink=True
        )
    except Sk8rError as exc:
        _add_omission(omissions, section, "error", _scrub(project, str(exc), options.max_line_chars))
        return None, "error"
    try:
        if not target.exists():
            label = _safe_path_label(rel_path, section=section)
            msg = clip_text(f"{label} does not exist yet.", options.max_line_chars)[0]
            _add_omission(omissions, section, "missing", msg)
            return None, "missing"
        st = target.lstat()
    except (Sk8rError, OSError) as exc:
        _add_omission(omissions, section, "error", _scrub(project, str(exc), options.max_line_chars))
        return None, "error"
    if not stat.S_ISREG(st.st_mode):
        _add_omission(omissions, section, "error", f"Configured {section} path is not a regular file.")
        return None, "error"
    return target, "ok"


def collect_pulse(
    project: Project,
    plan_rel: str,
    options: ContextOptions,
    omissions: list[ContextOmission],
    *,
    rules: PrivacyRules | None = None,
) -> PulseBrief:
    plan_file, outcome = _resolve_readable_record(
        project, plan_rel, section="pulse", rules=rules, options=options, omissions=omissions
    )
    if outcome != "ok" or plan_file is None:
        exists: bool | None = False if outcome == "missing" else None
        return PulseBrief(available=False, plan_exists=exists, state=outcome)

    plan_label = _safe_path_label(plan_rel, section="pulse")
    try:
        with plan_file.open("rb") as handle:
            raw = handle.read(MAX_PLAN_READ_BYTES + 1)
    except OSError as exc:
        _add_omission(
            omissions,
            "pulse",
            "error",
            _scrub(project, f"Could not read {plan_label}: {exc}", options.max_line_chars),
        )
        return PulseBrief(available=False, plan_exists=True, state="unreadable")

    oversized = len(raw) > MAX_PLAN_READ_BYTES
    body = raw[:MAX_PLAN_READ_BYTES]
    if not is_utf8_text(body, complete=not oversized):
        msg = clip_text(f"{plan_label} is not UTF-8 text.", options.max_line_chars)[0]
        _add_omission(omissions, "pulse", "error", msg)
        return PulseBrief(available=False, plan_exists=True, state="unreadable")

    text = body.decode("utf-8", errors="replace")
    found, raw_in_progress, raw_next, _ = parse_pulse_block(text)
    if not found:
        if oversized:
            _add_omission(
                omissions,
                "pulse",
                "truncated",
                f"No `## Pulse` section found within the {MAX_PLAN_READ_BYTES}-byte cap.",
            )
            return PulseBrief(available=False, plan_exists=True, state="truncated", truncated=True)
        msg = clip_text(f"{plan_label} has no `## Pulse` section.", options.max_line_chars)[0]
        _add_omission(omissions, "pulse", "missing", msg)
        return PulseBrief(available=False, plan_exists=True, state="resting")

    clean_in_progress = tuple(sanitize_display_text(item) for item in raw_in_progress)
    clean_next = sanitize_display_text(raw_next) if raw_next is not None else None
    raw_warnings = collect_pulse_warnings(
        plan_rel, clean_in_progress, clean_next, parse_task_statuses(text)
    )

    any_clipped = False
    shown_items: list[str] = []
    for item in clean_in_progress[: options.pulse_item_limit]:
        clipped, was_clipped = clip_text(item, options.max_line_chars)
        any_clipped = any_clipped or was_clipped
        shown_items.append(clipped)

    clipped_next: str | None = None
    if clean_next is not None:
        clipped_next, next_clipped = clip_text(clean_next, options.max_line_chars)
        any_clipped = any_clipped or next_clipped

    shown_warnings: list[PulseWarning] = []
    for warn in raw_warnings[: options.pulse_item_limit]:
        clipped_msg, warn_clipped = clip_text(warn.message, options.max_line_chars)
        any_clipped = any_clipped or warn_clipped
        shown_warnings.append(PulseWarning(code=warn.code, message=clipped_msg))

    omitted_items = max(0, len(clean_in_progress) - len(shown_items))
    omitted_warnings = max(0, len(raw_warnings) - len(shown_warnings))
    if omitted_items > 0:
        _add_omission(
            omissions,
            "pulse",
            "truncated",
            f"Showing {len(shown_items)} of {len(clean_in_progress)} in-progress Pulse items.",
            omitted_count=omitted_items,
        )
    if omitted_warnings > 0:
        _add_omission(
            omissions,
            "pulse",
            "truncated",
            f"Showing {len(shown_warnings)} of {len(raw_warnings)} Pulse warnings.",
            omitted_count=omitted_warnings,
        )
    if oversized:
        _add_omission(omissions, "pulse", "truncated", f"Plan read capped at {MAX_PLAN_READ_BYTES} bytes.")
    if any_clipped:
        _add_omission(
            omissions, "pulse", "truncated", f"Pulse text clipped to {options.max_line_chars} characters."
        )

    truncated = any_clipped or oversized or omitted_items > 0 or omitted_warnings > 0
    return PulseBrief(
        available=True,
        plan_exists=True,
        state="beating" if clean_in_progress else "resting",
        in_progress=tuple(shown_items),
        total_in_progress=len(clean_in_progress),
        next_step=clipped_next,
        warnings=tuple(shown_warnings),
        truncated=truncated,
    )


def collect_log(
    project: Project,
    log_rel: str,
    options: ContextOptions,
    omissions: list[ContextOmission],
    *,
    rules: PrivacyRules | None = None,
) -> LogBrief:
    if options.log_limit == 0:
        _add_omission(omissions, "log", "disabled", "Recent log omitted by log_limit=0.")
        return LogBrief(available=False, log_exists=None)

    log_file, outcome = _resolve_readable_record(
        project, log_rel, section="log", rules=rules, options=options, omissions=omissions
    )
    if outcome != "ok" or log_file is None:
        exists: bool | None = False if outcome == "missing" else None
        return LogBrief(available=False, log_exists=exists)

    log_label = _safe_path_label(log_rel, section="log")
    try:
        selected, has_more = read_log_tail_bounded(
            log_file, limit=options.log_limit, max_bytes=MAX_LOG_READ_BYTES
        )
    except OSError as exc:
        _add_omission(
            omissions,
            "log",
            "error",
            _scrub(project, f"Could not read {log_label}: {exc}", options.max_line_chars),
        )
        return LogBrief(available=False, log_exists=True)

    any_clipped = False
    any_id_omitted = False
    entries: list[LogEntry] = []
    for entry in selected:
        rec_id, o1 = bound_identifier(entry.record_id, MAX_IDENTIFIER_CHARS)
        ts, o2 = bound_identifier(entry.timestamp, MAX_IDENTIFIER_CHARS)
        actor, o3 = bound_identifier(entry.actor, MAX_IDENTIFIER_CHARS)
        msg, c4 = clip_text(entry.message, options.max_line_chars)
        any_id_omitted = any_id_omitted or o1 or o2 or o3
        any_clipped = any_clipped or c4
        entries.append(LogEntry(record_id=rec_id or "", timestamp=ts or "", actor=actor or "", message=msg))

    if has_more:
        _add_omission(
            omissions, "log", "truncated", f"Showing latest {len(entries)} log entries; older entries omitted."
        )
    if any_clipped:
        _add_omission(
            omissions, "log", "truncated", f"Log entry text clipped to {options.max_line_chars} characters."
        )
    if any_id_omitted:
        _add_omission(
            omissions, "log", "truncated", f"Oversized log identifier fields omitted (>{MAX_IDENTIFIER_CHARS} chars)."
        )

    return LogBrief(
        available=True,
        log_exists=True,
        entries=tuple(entries),
        has_more=has_more,
        truncated=has_more or any_clipped or any_id_omitted,
    )
