"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-27
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import os
import stat
import uuid
from collections.abc import Callable
from pathlib import Path

from sk8r.core.errors import BackupError, ConcurrentChangeError, Sk8rError
from sk8r.core.paths import assert_no_links_within, assert_safe_private_path
from sk8r.core.safewrite.backup import verify_backup_file, write_verified_backup
from sk8r.core.safewrite.snapshot import (
    FileSnapshot,
    clear_readonly,
    read_regular_bytes,
    sha256_bytes,
    snapshot_file,
)
from sk8r.core.undo.line_endings import file_matches, find_append
from sk8r.core.undo.models import UndoOutcome, UndoRecord, is_valid_sha256
from sk8r.core.undo.verify import read_slice


def fail_outcome(rec: UndoRecord, reason: str | None, backup_path: Path | None = None) -> UndoOutcome:
    return UndoOutcome(record=rec, undone=False, reason=reason, backup_path=backup_path)


def keep_copy(backups_dir: Path, rec: UndoRecord, data: bytes, expected_sha256: str | None) -> Path:
    digest = sha256_bytes(data)
    if digest != expected_sha256:
        raise ConcurrentChangeError("The text to keep isn't the text that undo would remove.")
    suffix = f".{digest[:12]}.undone"
    existing = assert_safe_private_path(backups_dir.parent, backups_dir / f"{rec.record_id}{suffix}")
    if existing.exists():
        if existing.lstat().st_nlink != 1:
            raise BackupError(f"`{existing}` has another name through a hard link")
        verify_backup_file(existing, data, digest)
        return existing
    return write_verified_backup(backups_dir, rec.record_id, suffix, data, digest)


def atomic_restore_bytes(
    project_root: Path,
    backups_dir: Path,
    rec: UndoRecord,
    target: Path,
    data: bytes,
    backup_path: Path | None,
    *,
    expected_snapshot: FileSnapshot,
    before_replace_hook: Callable[[Path], object] | None,
) -> UndoOutcome:
    stage = target.parent / f".sk8r-undo-{rec.record_id}-{uuid.uuid4().hex[:8]}.tmp"
    created_stage = False
    try:
        fd = os.open(stage, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        created_stage = True
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if before_replace_hook is not None:
            before_replace_hook(target)
        kept: Path | None = None
        try:
            assert_no_links_within(project_root, target, check_target=True)
            if expected_snapshot.exists:
                kept = keep_copy(backups_dir, rec, read_regular_bytes(target), expected_snapshot.sha256)
            recheck = snapshot_file(target, include_hash=True)
        except BackupError as exc:
            stage.unlink(missing_ok=True)
            return fail_outcome(rec, f"couldn't keep a copy of it ({exc})", backup_path)
        except Sk8rError:
            stage.unlink(missing_ok=True)
            return fail_outcome(rec, "it changed while sk8r was working", backup_path)
        if not recheck.matches_exact(expected_snapshot):
            stage.unlink(missing_ok=True)
            return fail_outcome(rec, "it changed while sk8r was working", backup_path)
        if target.exists():
            if os.name != "nt":
                try:
                    os.chmod(stage, stat.S_IMODE(os.lstat(target).st_mode))
                except OSError:
                    pass
            clear_readonly(target)
        os.replace(stage, target)
        return UndoOutcome(record=rec, undone=True, backup_path=backup_path, kept_path=kept)
    except OSError as exc:
        if created_stage:
            stage.unlink(missing_ok=True)
        return fail_outcome(rec, f"couldn't restore backup ({exc})", backup_path)


def apply_created_undo(
    project_root: Path,
    backups_dir: Path,
    rec: UndoRecord,
    target: Path,
    before_replace_hook: Callable[[Path], object] | None,
) -> UndoOutcome:
    try:
        assert_no_links_within(project_root, target, check_target=True)
        snap = snapshot_file(target, include_hash=True)
    except Sk8rError:
        return fail_outcome(rec, "it changed while sk8r was working")
    if (
        not snap.exists
        or not is_valid_sha256(rec.after_sha256)
        or not file_matches(target, snap.sha256, rec.after_sha256)
    ):
        return fail_outcome(rec, "it has changed since")
    if before_replace_hook is not None:
        before_replace_hook(target)
    try:
        assert_no_links_within(project_root, target, check_target=True)
        kept = keep_copy(backups_dir, rec, read_regular_bytes(target), snap.sha256)
        recheck = snapshot_file(target, include_hash=True)
    except BackupError as exc:
        return fail_outcome(rec, f"couldn't keep a copy of it ({exc})")
    except (OSError, Sk8rError):
        return fail_outcome(rec, "it changed while sk8r was working")
    if not recheck.matches_exact(snap):
        return fail_outcome(rec, "it changed while sk8r was working")
    clear_readonly(target)
    try:
        target.unlink()
    except OSError as exc:
        return fail_outcome(rec, f"couldn't remove it ({exc})")
    return UndoOutcome(record=rec, undone=True, kept_path=kept)


def find_tail_to_remove(rec: UndoRecord, target: Path, size: int) -> tuple[int, str] | None:
    assert rec.append_offset is not None and rec.append_length is not None and rec.append_sha256 is not None
    if size == rec.append_offset + rec.append_length:
        tail = read_slice(target, rec.append_offset, rec.append_length)
        if len(tail) == rec.append_length and sha256_bytes(tail) == rec.append_sha256:
            return rec.append_offset, rec.append_sha256
    try:
        data = read_regular_bytes(target)
    except (OSError, Sk8rError):
        return None
    found = find_append(data, rec.append_offset, rec.append_length, rec.append_sha256)
    return (found[1], sha256_bytes(data[found[1] :])) if found is not None else None


def apply_bounded_append_undo(
    project_root: Path,
    backups_dir: Path,
    rec: UndoRecord,
    target: Path,
    backup_path: Path | None,
    before_replace_hook: Callable[[Path], object] | None,
) -> UndoOutcome:
    try:
        assert_no_links_within(project_root, target, check_target=True)
        snap = snapshot_file(target, include_hash=False)
    except Sk8rError:
        return fail_outcome(rec, "it changed while sk8r was working", backup_path)
    observed = find_tail_to_remove(rec, target, snap.size) if snap.exists else None
    if observed is None:
        return fail_outcome(rec, "it has changed since", backup_path)
    keep, tail_sha256 = observed
    if before_replace_hook is not None:
        before_replace_hook(target)
    try:
        assert_no_links_within(project_root, target, check_target=True)
        removed = read_slice(target, keep, snap.size - keep)
        kept = keep_copy(backups_dir, rec, removed, tail_sha256)
        recheck = snapshot_file(target, include_hash=False)
    except BackupError as exc:
        return fail_outcome(rec, f"couldn't keep a copy of it ({exc})", backup_path)
    except (OSError, Sk8rError):
        return fail_outcome(rec, "it changed while sk8r was working", backup_path)
    if not recheck.matches_metadata(snap) or find_tail_to_remove(rec, target, recheck.size) != observed:
        return fail_outcome(rec, "it changed while sk8r was working", backup_path)
    clear_readonly(target)
    try:
        with target.open("r+b") as handle:
            handle.truncate(keep)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        return fail_outcome(rec, f"couldn't truncate appended bytes ({exc})", backup_path)
    return UndoOutcome(record=rec, undone=True, backup_path=backup_path, kept_path=kept)
