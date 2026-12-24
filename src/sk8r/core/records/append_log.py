"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/records.md
"""

from __future__ import annotations

from datetime import UTC, datetime

from sk8r.core.errors import RecordsError
from sk8r.core.messages import MessageCatalogue
from sk8r.core.records.models import LogEntry, sanitize_display_text
from sk8r.core.safewrite import SafeFileWriter, WriteReceipt, new_record_id


def append_log_action(
    log_rel: str,
    writer: SafeFileWriter,
    catalogue: MessageCatalogue,
    *,
    local_mode: bool = False,
    message: str | None = None,
    message_id: str | None = None,
    message_kwargs: dict[str, object] | None = None,
    actor: str = "sk8r",
) -> tuple[LogEntry, WriteReceipt]:
    if message_id is not None:
        canonical = catalogue.render_for_log(message_id, **(message_kwargs or {}))
    elif message is not None:
        canonical = message
    else:
        raise RecordsError("sk8r: log entry needs a message or message ID.")

    lines = [line.strip() for line in canonical.splitlines() if sanitize_display_text(line).strip()]
    one_line = sanitize_display_text(" ".join(lines)).strip()
    if not one_line:
        raise RecordsError("sk8r: log entry can't be empty.")
    safe_actor = sanitize_display_text(actor).replace("|", "/").strip() or "sk8r"
    record_id = new_record_id("log")
    timestamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"- {timestamp} | {record_id} | {safe_actor} | {one_line}\n"
    receipt = writer.append_bytes(
        log_rel,
        line.encode(),
        local_state=local_mode,
        ensure_leading_newline=True,
    )
    return LogEntry(record_id=record_id, timestamp=timestamp, actor=safe_actor, message=one_line), receipt
