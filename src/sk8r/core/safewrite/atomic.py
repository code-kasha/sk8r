"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from pathlib import Path

from sk8r.core.errors import ConcurrentChangeError, Sk8rError
from sk8r.core.paths import assert_no_links_within
from sk8r.core.safewrite.backup import backup_existing_file, preserve_unfinished_bytes
from sk8r.core.safewrite.file_ops import ensure_parents_safe
from sk8r.core.safewrite.snapshot import (
    FileSnapshot,
    WriteReceipt,
    clear_readonly,
    fsync_directory,
    new_record_id,
    snapshot_file,
)


def write_atomic_bytes(
    base: Path,
    target: Path,
    rel: str,
    content: bytes,
    *,
    backups_dir: Path,
    unfinished_dir: Path,
    expected_snapshot: FileSnapshot | None,
    create_parents: bool,
    local_state: bool,
    kind: str | None,
    before_replace_hook: Callable[[Path], object] | None,
    backup_verifier: Callable[[Path, bytes, str], object] | None,
) -> WriteReceipt:
    before = snapshot_file(target, include_hash=True)
    if expected_snapshot is not None and not before.matches_exact(expected_snapshot):
        preserved = preserve_unfinished_bytes(unfinished_dir, new_record_id("unfin"), content)
        raise ConcurrentChangeError(
            f"sk8r: `{rel}` changed while sk8r was working; nothing was written. Run the command again.",
            message_id="core.09e",
            details={"preserved_path": str(preserved) if preserved else None},
        )

    orig_mode: int | None = None
    if before.exists and os.name != "nt":
        try:
            orig_mode = stat.S_IMODE(os.lstat(target).st_mode)
        except OSError:
            orig_mode = None

    record_id = new_record_id("wr")
    backup_path = (
        backup_existing_file(backups_dir, target, record_id, before, backup_verifier)
        if before.exists
        else None
    )
    if create_parents:
        ensure_parents_safe(base, target.parent)
    elif not target.parent.is_dir():
        raise Sk8rError(f"sk8r: can't write `{rel}`: parent folder doesn't exist.", message_id="core.09d")

    stage_path = target.parent / f".sk8r-stage-{record_id}.tmp"
    try:
        fd = os.open(stage_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if orig_mode is not None:
            try:
                os.chmod(stage_path, orig_mode)
            except OSError:
                pass
    except OSError as exc:
        stage_path.unlink(missing_ok=True)
        raise Sk8rError(f"sk8r: can't write `{rel}`: {exc}.", message_id="core.09d") from exc

    try:
        if before_replace_hook is not None:
            before_replace_hook(target)
        assert_no_links_within(base, target, check_target=True)
        if not snapshot_file(target, include_hash=True).matches_exact(before):
            preserved = preserve_unfinished_bytes(unfinished_dir, record_id, content)
            raise ConcurrentChangeError(
                f"sk8r: `{rel}` changed while sk8r was working; nothing was written. Run the command again.",
                message_id="core.09e",
                details={"preserved_path": str(preserved) if preserved else None},
            )
        if before.exists:
            clear_readonly(target)
        try:
            os.replace(stage_path, target)
        except OSError as exc:
            raise Sk8rError(f"sk8r: can't write `{rel}`: {exc}.", message_id="core.09d") from exc
        fsync_directory(target.parent)
    except (Sk8rError, OSError) as exc:
        stage_path.unlink(missing_ok=True)
        if not isinstance(exc, ConcurrentChangeError):
            preserved = preserve_unfinished_bytes(unfinished_dir, record_id, content)
            if isinstance(exc, Sk8rError) and preserved is not None:
                exc.details["preserved_path"] = str(preserved)
        raise

    return WriteReceipt(
        record_id=record_id,
        relative_path=rel,
        target_path=target,
        kind=kind or ("modified" if before.exists else "created"),
        before_snapshot=before,
        after_snapshot=snapshot_file(target, include_hash=True),
        backup_path=backup_path,
        committed=True,
        local_only=local_state,
    )
