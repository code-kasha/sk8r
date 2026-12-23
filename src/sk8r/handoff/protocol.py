"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Carbon (High), Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/handoff.md
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, runtime_checkable

from sk8r.core.errors import HandoffError
from sk8r.handoff.models import Handoff, HandoffSummary


@runtime_checkable
class HandoffStorage(Protocol):
    def write(self, handoff: Handoff) -> Handoff: ...

    def read(self, handoff_id: str) -> Handoff: ...

    def latest(
        self,
        *,
        to_actor: str | None = None,
        status: str | None = None,
    ) -> Handoff | None: ...

    def list_summaries(
        self,
        *,
        status: str | None = None,
        to_actor: str | None = None,
        limit: int = 20,
    ) -> tuple[HandoffSummary, ...]: ...

    def count_open(self) -> int: ...

    def update_status(self, handoff_id: str, status: str) -> Handoff: ...


@runtime_checkable
class ShareableStorage(Protocol):
    def set_share_handoffs(self, share: bool) -> None: ...


StorageFactory = Callable[..., HandoffStorage]

_STORAGE_BACKENDS: dict[str, StorageFactory] = {}


def register_storage_backend(name: str, factory: StorageFactory) -> None:
    key = name.strip().lower()
    if not key:
        raise HandoffError("Storage backend name must not be empty.")
    _STORAGE_BACKENDS[key] = factory


def get_storage_backend(name: str) -> StorageFactory:
    key = name.strip().lower()
    factory = _STORAGE_BACKENDS.get(key)
    if factory is None:
        known = ", ".join(sorted(_STORAGE_BACKENDS)) or "none"
        raise HandoffError(f"Unknown handoff storage backend {name!r}; registered: {known}.")
    return factory


def list_storage_backends() -> tuple[str, ...]:
    return tuple(sorted(_STORAGE_BACKENDS))
