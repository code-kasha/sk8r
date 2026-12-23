"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), GPT-6.3 Astra, Claude Opus 5.5, Claude Opus 5.6, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/handoff.md
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sk8r.core.project import Project
from sk8r.handoff.models import (
    Handoff,
    HandoffSummary,
    format_utc_timestamp,
    generate_handoff_id,
    validate_handoff,
    validate_handoff_status,
)
from sk8r.handoff.protocol import HandoffStorage, ShareableStorage, get_storage_backend


class HandoffService:
    def __init__(self, storage: HandoffStorage) -> None:
        self.storage = storage

    def create(
        self,
        *,
        from_actor: str,
        summary: str,
        to_actor: str | None = None,
        next_steps: Sequence[str] = (),
        refs: Sequence[str] = (),
        branch: str | None = None,
        head_commit: str | None = None,
        notes: str = "",
        now: datetime | None = None,
    ) -> Handoff:
        handoff = validate_handoff(
            Handoff(
                handoff_id=generate_handoff_id(now),
                created_at=format_utc_timestamp(now),
                from_actor=from_actor,
                to_actor=to_actor,
                status="open",
                summary=summary,
                next_steps=tuple(next_steps),
                refs=tuple(refs),
                branch=branch,
                head_commit=head_commit,
                notes=notes,
            )
        )
        return self.storage.write(handoff)

    def read(self, handoff_id: str) -> Handoff:
        return self.storage.read(handoff_id)

    def latest(
        self,
        *,
        to_actor: str | None = None,
        status: str | None = None,
    ) -> Handoff | None:
        return self.storage.latest(to_actor=to_actor, status=status)

    def list_summaries(
        self,
        *,
        status: str | None = None,
        to_actor: str | None = None,
        limit: int = 20,
    ) -> tuple[HandoffSummary, ...]:
        return self.storage.list_summaries(status=status, to_actor=to_actor, limit=limit)

    def count_open(self) -> int:
        return self.storage.count_open()

    def close(self, handoff_id: str, *, status: str = "done") -> Handoff:
        target_status = validate_handoff_status(status, close_only=True)
        return self.storage.update_status(handoff_id, target_status)


def open_handoff_service(
    project: Project,
    *,
    handoffs_path: str | None = None,
    share_handoffs: bool | None = None,
    backend: str = "markdown",
) -> HandoffService:
    resolved_handoffs = handoffs_path
    resolved_share = bool(share_handoffs)
    if resolved_handoffs is None:
        loaded = project.load_settings()
        resolved_handoffs = str(loaded.get("project", "handoffs"))
        if share_handoffs is None:
            resolved_share = bool(loaded.get("project", "share_handoffs"))
    factory = get_storage_backend(backend)
    storage = factory(
        project.project_root,
        handoffs_rel=resolved_handoffs,
        state_dir=project.state_dir,
        writer=project.writer,
        local_mode=project.local_mode,
    )
    if isinstance(storage, ShareableStorage):
        storage.set_share_handoffs(resolved_share)
    return HandoffService(storage)
