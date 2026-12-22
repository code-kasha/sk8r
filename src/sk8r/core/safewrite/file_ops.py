"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from sk8r.core.errors import (
    ConcurrentChangeError,
    NonRegularFileError,
    Sk8rError,
    SymlinkRefusedError,
)
from sk8r.core.paths import assert_no_links_within, is_link_or_reparse
from sk8r.core.safewrite.backup import backup_existing_file
from sk8r.core.safewrite.snapshot import (
    FileSnapshot,
    WriteReceipt,
    clear_readonly,
    new_record_id,
    snapshot_file,
)


def ensure_parents_safe(base: Path, parent: Path) -> None:
    assert_no_links_within(base, parent, check_target=True)
    current = base
    for part in parent.relative_to(base).parts:
        current = current / part
        if is_link_or_reparse(current):
            raise SymlinkRefusedError(
                f"sk8r: `{current}` is a link, and sk8r doesn't write through links. Replace it with a regular file first.",
                message_id="core.09a",
            )
        if current.exists():
            if not current.is_dir():
                raise NonRegularFileError(
                    f"sk8r: `{current}` isn't a folder; nothing was written.",
                    message_id="core.09b",
                )
        else:
            current.mkdir()


def remove_file_unlocked(
    base: Path,
    target: Path,
    rel: str,
    *,
    backups_dir: Path,
    expected_snapshot: FileSnapshot | None,
    local_state: bool,
    before_replace_hook: Callable[[Path], object] | None,
    backup_verifier: Callable[[Path, bytes, str], object] | None,
) -> WriteReceipt:
    before = snapshot_file(target, include_hash=True)
    if not before.exists:
        raise Sk8rError(f"sk8r: `{rel}` doesn't exist.", message_id="core.09c")
    if expected_snapshot is not None and not before.matches_exact(expected_snapshot):
        raise ConcurrentChangeError(
            f"sk8r: `{rel}` changed while sk8r was working; nothing was written. Run the command again.",
            message_id="core.09e",
        )
    record_id = new_record_id("rm")
    backup_path = backup_existing_file(backups_dir, target, record_id, before, backup_verifier)
    if before_replace_hook is not None:
        before_replace_hook(target)
    assert_no_links_within(base, target, check_target=True)
    if not snapshot_file(target, include_hash=True).matches_exact(before):
        raise ConcurrentChangeError(
            f"sk8r: `{rel}` changed while sk8r was working; nothing was written. Run the command again.",
            message_id="core.09e",
        )
    clear_readonly(target)
    target.unlink()
    return WriteReceipt(
        record_id=record_id,
        relative_path=rel,
        target_path=target,
        kind="deleted",
        before_snapshot=before,
        after_snapshot=FileSnapshot(exists=False),
        backup_path=backup_path,
        committed=True,
        local_only=local_state,
    )


def ensure_dir_unlocked(
    base: Path,
    target: Path,
    rel: str,
    *,
    local_state: bool,
) -> WriteReceipt | None:
    if target.exists():
        if is_link_or_reparse(target):
            raise SymlinkRefusedError(
                f"sk8r: `{rel}` is a link, and sk8r doesn't write through links. Replace it with a regular file first.",
                message_id="core.09a",
            )
        if not target.is_dir():
            raise NonRegularFileError(
                f"sk8r: `{rel}` isn't a folder; nothing was written.",
                message_id="core.09b",
            )
        return None
    ensure_parents_safe(base, target.parent)
    target.mkdir(exist_ok=False)
    return WriteReceipt(
        record_id=new_record_id("dir"),
        relative_path=rel,
        target_path=target,
        kind="dir_created",
        before_snapshot=FileSnapshot(exists=False),
        after_snapshot=FileSnapshot(exists=True),
        backup_path=None,
        committed=True,
        local_only=local_state,
    )
