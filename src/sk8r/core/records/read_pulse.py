"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/records.md
"""

from __future__ import annotations

import json
from pathlib import Path

from sk8r.core.errors import LockBusyError, Sk8rError
from sk8r.core.records.models import PulseState, PulseWarning, sanitize_display_text
from sk8r.core.records.pulse_format import (
    collect_pulse_warnings,
    is_utf8_text,
    parse_pulse_block,
    parse_task_statuses,
)
from sk8r.core.safewrite import SafeFileWriter


def _load_seen_notices(notices_file: Path) -> dict[str, str]:
    if not notices_file.exists():
        return {}
    try:
        data = json.loads(notices_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def _filter_warnings(
    notices_file: Path,
    writer: SafeFileWriter,
    chat_id: str,
    warnings: tuple[PulseWarning, ...],
    *,
    new_chat: bool,
) -> tuple[PulseWarning, ...]:
    seen = _load_seen_notices(notices_file)
    if not warnings:
        if chat_id in seen:
            seen.pop(chat_id, None)
            try:
                writer.write_text("pulse_notices.json", json.dumps(seen, sort_keys=True, indent=2) + "\n", local_state=True)
            except (LockBusyError, Sk8rError, OSError):
                pass
        return ()
    signature = "|".join(f"{w.code}:{w.message}" for w in warnings)
    if not new_chat and seen.get(chat_id) == signature:
        return ()
    seen[chat_id] = signature
    try:
        writer.write_text("pulse_notices.json", json.dumps(seen, sort_keys=True, indent=2) + "\n", local_state=True)
    except (LockBusyError, Sk8rError, OSError):
        pass
    return warnings


def read_pulse_action(
    plan_file: Path,
    plan_rel: str,
    notices_file: Path,
    writer: SafeFileWriter,
    *,
    chat_id: str = "default",
    new_chat: bool = False,
    max_pulse_bytes: int = 16384,
    check_consistency: bool = True,
    max_plan_bytes: int = 262144,
) -> PulseState:
    if not plan_file.exists():
        warning = PulseWarning(code="missing_plan", message=f"`{plan_rel}` doesn't exist yet.")
        return PulseState(
            found=False,
            state="resting",
            in_progress=(),
            next_step=None,
            warnings=(warning,),
            visible_warnings=_filter_warnings(notices_file, writer, chat_id, (warning,), new_chat=new_chat),
            can_commit=True,
        )

    with plan_file.open("rb") as handle:
        head = handle.read(max_pulse_bytes)
    head_text = head.decode("utf-8", errors="replace")
    found, raw_in_progress, raw_next, _ = parse_pulse_block(head_text)
    clean_in_progress = tuple(sanitize_display_text(item) for item in raw_in_progress)
    clean_next = sanitize_display_text(raw_next) if raw_next is not None else None

    if not found and not is_utf8_text(head, complete=len(head) < max_pulse_bytes):
        warnings = [PulseWarning("unreadable_plan", f"`{plan_rel}` isn't UTF-8 text, so sk8r can't read its Pulse.")]
    elif not found:
        warnings = [PulseWarning(code="missing_pulse", message=f"`{plan_rel}` has no Pulse section.")]
    else:
        statuses: dict[str, bool] | None = None
        raw = head
        if check_consistency:
            with plan_file.open("rb") as handle:
                raw = handle.read(max_plan_bytes)
            statuses = parse_task_statuses(raw.decode("utf-8", errors="replace"))
        warnings = list(collect_pulse_warnings(plan_rel, clean_in_progress, clean_next, statuses))
        if not is_utf8_text(raw, complete=len(raw) < (max_plan_bytes if check_consistency else max_pulse_bytes)):
            warnings.append(
                PulseWarning("unreadable_plan", f"`{plan_rel}` isn't UTF-8 text, so sk8r can't update its Pulse.")
            )

    warning_tuple = tuple(warnings)
    return PulseState(
        found=found,
        state="beating" if (found and clean_in_progress) else "resting",
        in_progress=clean_in_progress,
        next_step=clean_next,
        warnings=warning_tuple,
        visible_warnings=_filter_warnings(notices_file, writer, chat_id, warning_tuple, new_chat=new_chat),
        can_commit=True,
    )
