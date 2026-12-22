"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/records.md
"""

from __future__ import annotations

from pathlib import Path

from sk8r.core.errors import RecordsError
from sk8r.core.records.pulse_format import (
    extract_preserved_pulse_lines,
    parse_pulse_block,
    render_pulse_section,
)
from sk8r.core.safewrite import SafeFileWriter, WriteReceipt, snapshot_file


def update_pulse_action(
    plan_file: Path,
    plan_rel: str,
    writer: SafeFileWriter,
    *,
    local_mode: bool = False,
    in_progress: tuple[str, ...] | list[str] | None = None,
    next_step: str | None = None,
    clear_next: bool = False,
) -> WriteReceipt:
    if next_step is not None and ("\n" in next_step or "\r" in next_step):
        raise RecordsError("sk8r: Next should be one line of text.", message_id="core.14b")
    if in_progress is not None:
        for item in in_progress:
            if "\n" in item or "\r" in item or not item.strip():
                raise RecordsError("sk8r: Each in-progress item should be one line of text.", message_id="core.14b")

    snap = snapshot_file(plan_file, include_hash=True)
    has_bom = False
    if snap.exists:
        try:
            raw_bytes = plan_file.read_bytes()
        except OSError as exc:
            raise RecordsError(f"sk8r: can't read `{plan_rel}`: {exc}.", message_id="core.09c") from exc
        has_bom = raw_bytes.startswith(b"\xef\xbb\xbf")
        try:
            existing_text = (raw_bytes[3:] if has_bom else raw_bytes).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise RecordsError(f"sk8r: `{plan_rel}` isn't UTF-8 text ({exc}).", message_id="core.05d") from exc
    else:
        existing_text = "# Plan\n\n"

    newline = "\r\n" if "\r\n" in existing_text else "\n"
    found, cur_in_progress, cur_next, span = parse_pulse_block(existing_text)

    new_in_progress = tuple(in_progress) if in_progress is not None else cur_in_progress
    new_next = None if clear_next else (next_step.strip() if next_step is not None else cur_next)
    lines = existing_text.splitlines(keepends=True)
    preserved = extract_preserved_pulse_lines(lines[span[0] + 1 : span[1]]) if (found and span is not None) else ()
    rendered = render_pulse_section(
        new_in_progress,
        new_next,
        newline=newline,
        preserved_lines=preserved,
    )

    if found and span is not None:
        updated = "".join(lines[: span[0]]) + rendered + "".join(lines[span[1] :])
    elif lines and lines[0].lstrip().startswith("# "):
        insert_at = 1
        while insert_at < len(lines) and not lines[insert_at].strip():
            insert_at += 1
        prefix = "".join(lines[:insert_at])
        double_nl = newline + newline
        if not prefix.endswith(double_nl):
            prefix = prefix.rstrip("\r\n") + double_nl
        updated = prefix + rendered + "".join(lines[insert_at:])
    else:
        updated = rendered + existing_text

    out_bytes = (b"\xef\xbb\xbf" if has_bom else b"") + updated.encode("utf-8")
    return writer.write_bytes(plan_rel, out_bytes, expected_snapshot=snap, local_state=local_mode)
