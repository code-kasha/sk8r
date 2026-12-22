"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from sk8r.core.errors import ConcurrentChangeError, Sk8rError
from sk8r.core.paths import assert_no_links_within
from sk8r.core.safewrite.backup import preserve_unfinished_bytes, write_verified_backup
from sk8r.core.safewrite.snapshot import (
    FileSnapshot,
    WriteReceipt,
    clear_readonly,
    new_record_id,
    read_tail_digest,
    sha256_bytes,
    snapshot_file,
)


def _needs_leading_newline(target: Path, size: int, chunk: bytes) -> bool:
    if size <= 0 or chunk.startswith(b"\n"):
        return False
    try:
        with target.open("rb") as handle:
            handle.seek(size - 1)
            return handle.read(1) != b"\n"
    except OSError:
        return False


def append_existing_bytes(
    base: Path,
    target: Path,
    rel: str,
    chunk: bytes,
    *,
    before: FileSnapshot,
    backups_dir: Path,
    unfinished_dir: Path,
    local_state: bool,
    ensure_leading_newline: bool = False,
    before_replace_hook: Callable[[Path], object] | None,
    backup_verifier: Callable[[Path, bytes, str], object] | None,
) -> WriteReceipt:
    if ensure_leading_newline and _needs_leading_newline(target, before.size, chunk):
        chunk = b"\n" + chunk
    before_tail = read_tail_digest(target, before.size)
    record_id = new_record_id("ap")
    chunk_digest = sha256_bytes(chunk)
    append_backup = write_verified_backup(
        backups_dir,
        record_id,
        ".append",
        chunk,
        chunk_digest,
        backup_verifier,
    )

    if before_replace_hook is not None:
        before_replace_hook(target)

    assert_no_links_within(base, target, check_target=True)
    recheck = snapshot_file(target, include_hash=False)
    if not recheck.matches_metadata(before) or read_tail_digest(target, recheck.size) != before_tail:
        preserved = preserve_unfinished_bytes(unfinished_dir, record_id, chunk)
        raise ConcurrentChangeError(
            f"sk8r: `{rel}` changed while sk8r was working; nothing was written. Run the command again.",
            message_id="core.09e",
            details={"preserved_path": str(preserved) if preserved else None},
        )

    clear_readonly(target)
    try:
        with target.open("r+b") as handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell() != before.size:
                preserved = preserve_unfinished_bytes(unfinished_dir, record_id, chunk)
                raise ConcurrentChangeError(
                    f"sk8r: `{rel}` changed while sk8r was working; nothing was written. Run the command again.",
                    message_id="core.09e",
                    details={"preserved_path": str(preserved) if preserved else None},
                )
            try:
                handle.write(chunk)
                handle.flush()
                os.fsync(handle.fileno())
            except OSError as exc:
                try:
                    handle.truncate(before.size)
                    handle.flush()
                    os.fsync(handle.fileno())
                except OSError:
                    pass
                preserved = preserve_unfinished_bytes(unfinished_dir, record_id, chunk)
                raise Sk8rError(
                    f"sk8r: can't write `{rel}`: {exc}.",
                    message_id="core.09d",
                    details={"preserved_path": str(preserved) if preserved else None},
                ) from exc
    except (ConcurrentChangeError, Sk8rError):
        raise
    except OSError as exc:
        preserved = preserve_unfinished_bytes(unfinished_dir, record_id, chunk)
        raise Sk8rError(
            f"sk8r: can't write `{rel}`: {exc}.",
            message_id="core.09d",
            details={"preserved_path": str(preserved) if preserved else None},
        ) from exc

    after = snapshot_file(target, include_hash=False)
    return WriteReceipt(
        record_id=record_id,
        relative_path=rel,
        target_path=target,
        kind="appended",
        before_snapshot=before,
        after_snapshot=after,
        backup_path=append_backup,
        committed=True,
        local_only=local_state,
        append_offset=before.size,
        append_length=len(chunk),
        append_sha256=chunk_digest,
    )
