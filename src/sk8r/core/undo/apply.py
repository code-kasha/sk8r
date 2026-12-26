"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-27
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from sk8r.core.errors import Sk8rError, SymlinkRefusedError, UnsafePathError
from sk8r.core.paths import (
    assert_no_links_within,
    is_link_or_reparse,
    resolve_project_path,
    validate_relative_path,
)
from sk8r.core.safewrite.file_ops import ensure_parents_safe
from sk8r.core.safewrite.snapshot import snapshot_file
from sk8r.core.undo.line_endings import file_matches
from sk8r.core.undo.models import UndoOutcome, UndoRecord, is_valid_sha256
from sk8r.core.undo.restore import (
    apply_bounded_append_undo,
    apply_created_undo,
    atomic_restore_bytes,
    fail_outcome,
)
from sk8r.core.undo.verify import safe_backup_path, validate_committed_integrity, verify_backup


def apply_single_record(
    project_root: Path,
    backups_dir: Path,
    rec: UndoRecord,
    blocked_paths: set[str],
    *,
    before_replace_hook: Callable[[Path], object] | None,
) -> UndoOutcome:
    try:
        clean_rel = validate_relative_path(rec.relative_path, allow_git_dir=False)
    except UnsafePathError:
        return fail_outcome(rec, "it's outside the project or inside `.git`")

    backup_path = safe_backup_path(backups_dir, rec.backup_name)
    if clean_rel in blocked_paths:
        return fail_outcome(rec, "a newer change to it couldn't be undone", backup_path)

    integrity_err = validate_committed_integrity(rec)
    if integrity_err is not None:
        return fail_outcome(rec, f"undo record is damaged ({integrity_err})", backup_path)

    try:
        target = resolve_project_path(
            project_root, clean_rel, allow_git_dir=False, check_target_symlink=True
        )
    except SymlinkRefusedError:
        return fail_outcome(rec, "it's now a link")
    except UnsafePathError:
        return fail_outcome(rec, "it's outside the project")

    if rec.kind == "created":
        return apply_created_undo(project_root, backups_dir, rec, target, before_replace_hook)
    if rec.is_bounded_append:
        return apply_bounded_append_undo(project_root, backups_dir, rec, target, backup_path, before_replace_hook)

    if rec.kind in ("modified", "appended"):
        ok, backup_bytes, err = verify_backup(backup_path, rec.before_sha256)
        if not ok or backup_bytes is None:
            return fail_outcome(rec, err, backup_path)
        try:
            assert_no_links_within(project_root, target, check_target=True)
            snap = snapshot_file(target, include_hash=True)
        except Sk8rError:
            return fail_outcome(rec, "it changed while sk8r was working", backup_path)
        if (
            not snap.exists
            or not is_valid_sha256(rec.after_sha256)
            or not file_matches(target, snap.sha256, rec.after_sha256)
        ):
            return fail_outcome(rec, "it has changed since", backup_path)
        return atomic_restore_bytes(
            project_root, backups_dir, rec, target, backup_bytes, backup_path,
            expected_snapshot=snap, before_replace_hook=before_replace_hook,
        )

    if rec.kind == "deleted":
        ok, backup_bytes, err = verify_backup(backup_path, rec.before_sha256)
        if not ok or backup_bytes is None:
            return fail_outcome(rec, err, backup_path)
        try:
            assert_no_links_within(project_root, target, check_target=True)
            snap = snapshot_file(target, include_hash=True)
        except Sk8rError:
            return fail_outcome(rec, "it changed while sk8r was working", backup_path)
        if snap.exists:
            return fail_outcome(rec, "a file already exists there now", backup_path)
        try:
            ensure_parents_safe(project_root, target.parent)
        except Sk8rError as exc:
            return fail_outcome(rec, str(exc), backup_path)
        return atomic_restore_bytes(
            project_root, backups_dir, rec, target, backup_bytes, backup_path,
            expected_snapshot=snap, before_replace_hook=before_replace_hook,
        )

    if rec.kind == "dir_created":
        if is_link_or_reparse(target) or not target.is_dir():
            return fail_outcome(rec, "it's no longer a folder")
        if any(target.iterdir()):
            return fail_outcome(
                rec,
                "its contents have changed since; if you don't need them, delete the folder yourself",
            )
        try:
            target.rmdir()
        except OSError as exc:
            return fail_outcome(rec, f"couldn't remove folder ({exc})")
        return UndoOutcome(record=rec, undone=True)

    return fail_outcome(rec, "unknown change kind")
