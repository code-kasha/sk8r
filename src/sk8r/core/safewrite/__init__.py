"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sk8r.core.safewrite.lock import WorkspaceLock, inspect_lock_file
    from sk8r.core.safewrite.snapshot import (
        FileSnapshot,
        WriteReceipt,
        new_record_id,
        read_tail_digest,
        sha256_bytes,
        sha256_file,
        snapshot_file,
    )
    from sk8r.core.safewrite.writer import SafeFileWriter

_EXPORTS: dict[str, str] = {
    "FileSnapshot": "sk8r.core.safewrite.snapshot",
    "SafeFileWriter": "sk8r.core.safewrite.writer",
    "WorkspaceLock": "sk8r.core.safewrite.lock",
    "WriteReceipt": "sk8r.core.safewrite.snapshot",
    "inspect_lock_file": "sk8r.core.safewrite.lock",
    "new_record_id": "sk8r.core.safewrite.snapshot",
    "read_tail_digest": "sk8r.core.safewrite.snapshot",
    "sha256_bytes": "sk8r.core.safewrite.snapshot",
    "sha256_file": "sk8r.core.safewrite.snapshot",
    "snapshot_file": "sk8r.core.safewrite.snapshot",
}

__all__ = [
    "FileSnapshot",
    "SafeFileWriter",
    "WorkspaceLock",
    "WriteReceipt",
    "inspect_lock_file",
    "new_record_id",
    "read_tail_digest",
    "sha256_bytes",
    "sha256_file",
    "snapshot_file",
]


def __getattr__(name: str) -> object:
    if (module_name := _EXPORTS.get(name)) is not None:
        value = getattr(import_module(module_name), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module 'sk8r.core.safewrite' has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
