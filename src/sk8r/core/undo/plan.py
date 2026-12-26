"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-27
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from sk8r.core.errors import Sk8rError, SymlinkRefusedError, UnsafePathError
from sk8r.core.paths import is_link_or_reparse, resolve_project_path, validate_relative_path
from sk8r.core.safewrite.snapshot import sha256_bytes, snapshot_file
from sk8r.core.undo.combine import path_key
from sk8r.core.undo.line_endings import file_matches, find_append, matches_except_line_endings
from sk8r.core.undo.models import (
    DamagedRecord,
    UndoPlan,
    UndoPlanItem,
    UndoRecord,
    is_valid_sha256,
)
from sk8r.core.undo.verify import (
    read_slice,
    safe_backup_path,
    sha256_prefix,
    validate_committed_integrity,
    verify_backup,
)

VirtualState = dict[str, tuple[bool, str | None, int | None, bytes | None]]


def _current_hash_state(
    target: Path,
    clean_rel: str,
    virtual_state: VirtualState,
) -> tuple[bool, str | None]:
    if clean_rel in virtual_state:
        exists, sha, virt_size, virt_bytes = virtual_state[clean_rel]
        if not exists:
            return False, None
        if sha is not None:
            return True, sha
        if virt_bytes is not None:
            return True, sha256_bytes(virt_bytes)
        if virt_size is not None:
            return True, sha256_prefix(target, virt_size)
    snap = snapshot_file(target, include_hash=True)
    return snap.exists, snap.sha256


def _holds_recorded_content(
    target: Path,
    clean_rel: str,
    virtual_state: VirtualState,
    current_sha256: str | None,
    expected_sha256: str | None,
) -> bool:
    if not is_valid_sha256(expected_sha256):
        return False
    if clean_rel not in virtual_state:
        return file_matches(target, current_sha256, expected_sha256)
    _, _, virt_size, virt_bytes = virtual_state[clean_rel]
    data = virt_bytes if virt_bytes is not None else read_slice(target, 0, virt_size or 0)
    return current_sha256 == expected_sha256 or matches_except_line_endings(data, expected_sha256)


def _block(
    blocked_paths: set[str],
    clean_rel: str,
    rec: UndoRecord,
    reason: str | None,
    backup_path: Path | None = None,
) -> UndoPlanItem:
    blocked_paths.add(clean_rel)
    return UndoPlanItem(record=rec, will_undo=False, reason=reason, backup_path=backup_path)


def _inspect_bounded_append(
    rec: UndoRecord,
    target: Path,
    clean_rel: str,
    backup_path: Path | None,
    blocked_paths: set[str],
    virtual_state: VirtualState,
) -> UndoPlanItem:
    assert (
        rec.append_offset is not None
        and rec.append_length is not None
        and rec.append_sha256 is not None
    )
    virt_bytes: bytes | None = None
    try:
        if clean_rel in virtual_state:
            exists, _, virt_size, virt_bytes = virtual_state[clean_rel]
            if not exists:
                return _block(blocked_paths, clean_rel, rec, "it was removed since")
            if virt_bytes is not None:
                cur_size = len(virt_bytes)
            else:
                cur_size = (
                    virt_size if virt_size is not None else snapshot_file(target, include_hash=False).size
                )
        else:
            snap = snapshot_file(target, include_hash=False)
            if not snap.exists:
                return _block(blocked_paths, clean_rel, rec, "it was removed since")
            cur_size = snap.size
    except SymlinkRefusedError:
        return _block(blocked_paths, clean_rel, rec, "it's now a link")
    except Sk8rError:
        return _block(blocked_paths, clean_rel, rec, "it isn't a regular file")
    end = rec.append_offset + rec.append_length
    tail = virt_bytes[rec.append_offset : end] if virt_bytes is not None else b""
    if virt_bytes is None and cur_size == end:
        tail = read_slice(target, rec.append_offset, rec.append_length)
    if cur_size == end and len(tail) == rec.append_length and sha256_bytes(tail) == rec.append_sha256:
        prefix = virt_bytes[: rec.append_offset] if virt_bytes is not None else None
        prefix_sha = sha256_bytes(prefix) if prefix is not None else None
        virtual_state[clean_rel] = (True, prefix_sha, rec.append_offset, prefix)
        return UndoPlanItem(record=rec, will_undo=True, backup_path=backup_path)
    data = virt_bytes if virt_bytes is not None else read_slice(target, 0, cur_size)
    found = find_append(data, rec.append_offset, rec.append_length, rec.append_sha256)
    if found is None:
        return _block(blocked_paths, clean_rel, rec, "it has changed since", backup_path)
    virtual_state[clean_rel] = (True, sha256_bytes(found[0]), len(found[0]), found[0])
    return UndoPlanItem(record=rec, will_undo=True, backup_path=backup_path)


def inspect_undo_record(
    project_root: Path,
    backups_dir: Path,
    rec: UndoRecord,
    *,
    blocked_paths: set[str],
    damaged_paths: set[str],
    scheduled_removals: set[str],
    virtual_state: VirtualState,
) -> UndoPlanItem:
    backup_path = safe_backup_path(backups_dir, rec.backup_name)
    try:
        clean_rel = validate_relative_path(rec.relative_path, allow_git_dir=False)
    except UnsafePathError:
        return _block(blocked_paths, rec.relative_path, rec, "it's outside the project or inside `.git`")

    if path_key(clean_rel) in damaged_paths:
        return _block(blocked_paths, clean_rel, rec, "part of its undo history is damaged", backup_path)
    if clean_rel in blocked_paths:
        return UndoPlanItem(
            record=rec,
            will_undo=False,
            reason="a newer change to it couldn't be undone",
            backup_path=backup_path,
        )

    integrity_err = validate_committed_integrity(rec)
    if integrity_err is not None:
        return _block(blocked_paths, clean_rel, rec, f"undo record is damaged ({integrity_err})", backup_path)

    try:
        target = resolve_project_path(
            project_root, clean_rel, allow_git_dir=False, check_target_symlink=True
        )
    except SymlinkRefusedError:
        return _block(blocked_paths, clean_rel, rec, "it's now a link")
    except UnsafePathError:
        return _block(blocked_paths, clean_rel, rec, "it's outside the project")

    if rec.kind == "created":
        try:
            exists, sha = _current_hash_state(target, clean_rel, virtual_state)
        except SymlinkRefusedError:
            return _block(blocked_paths, clean_rel, rec, "it's now a link")
        except Sk8rError:
            return _block(blocked_paths, clean_rel, rec, "it isn't a regular file")
        if not exists:
            return _block(blocked_paths, clean_rel, rec, "it's already gone")
        if not _holds_recorded_content(target, clean_rel, virtual_state, sha, rec.after_sha256):
            return _block(blocked_paths, clean_rel, rec, "it has changed since")
        scheduled_removals.add(clean_rel)
        virtual_state[clean_rel] = (False, None, None, None)
        return UndoPlanItem(record=rec, will_undo=True)

    if rec.is_bounded_append:
        return _inspect_bounded_append(rec, target, clean_rel, backup_path, blocked_paths, virtual_state)

    if rec.kind in ("modified", "appended"):
        ok, backup_bytes, err = verify_backup(backup_path, rec.before_sha256)
        if not ok or backup_bytes is None:
            return _block(blocked_paths, clean_rel, rec, err, backup_path)
        try:
            exists, sha = _current_hash_state(target, clean_rel, virtual_state)
        except SymlinkRefusedError:
            return _block(blocked_paths, clean_rel, rec, "it's now a link", backup_path)
        except Sk8rError:
            return _block(blocked_paths, clean_rel, rec, "it isn't a regular file", backup_path)
        if not exists:
            return _block(blocked_paths, clean_rel, rec, "it was removed since", backup_path)
        if not _holds_recorded_content(target, clean_rel, virtual_state, sha, rec.after_sha256):
            return _block(blocked_paths, clean_rel, rec, "it has changed since", backup_path)
        virtual_state[clean_rel] = (True, rec.before_sha256, len(backup_bytes), backup_bytes)
        return UndoPlanItem(record=rec, will_undo=True, backup_path=backup_path)

    if rec.kind == "deleted":
        ok, backup_bytes, err = verify_backup(backup_path, rec.before_sha256)
        if not ok or backup_bytes is None:
            return _block(blocked_paths, clean_rel, rec, err, backup_path)
        if virtual_state[clean_rel][0] if clean_rel in virtual_state else target.exists():
            return _block(blocked_paths, clean_rel, rec, "a file already exists there now", backup_path)
        virtual_state[clean_rel] = (True, rec.before_sha256, len(backup_bytes), backup_bytes)
        return UndoPlanItem(record=rec, will_undo=True, backup_path=backup_path)

    if rec.kind == "dir_created":
        if is_link_or_reparse(target):
            return _block(blocked_paths, clean_rel, rec, "it's now a link")
        if not target.exists():
            return _block(blocked_paths, clean_rel, rec, "it's already gone")
        if not target.is_dir():
            return _block(blocked_paths, clean_rel, rec, "it's no longer a folder")
        prefix = f"{clean_rel}/"
        has_restored_child = any(
            rel.startswith(prefix) and exists for rel, (exists, _, _, _) in virtual_state.items()
        )
        if has_restored_child or any(
            f"{clean_rel}/{child.name}" not in scheduled_removals for child in target.iterdir()
        ):
            return _block(
                blocked_paths,
                clean_rel,
                rec,
                "its contents have changed since; if you don't need them, delete the folder yourself",
            )
        scheduled_removals.add(clean_rel)
        return UndoPlanItem(record=rec, will_undo=True)

    return _block(blocked_paths, clean_rel, rec, "unknown change kind")


def latest_change(plan: UndoPlan) -> UndoPlan:
    for index, item in enumerate(plan.items, start=1):
        if item.will_undo:
            return replace(plan, items=plan.items[:index], older_count=len(plan.items) - index)
    return plan


def build_undo_plan(
    project_root: Path,
    backups_dir: Path,
    active: tuple[UndoRecord, ...],
    damaged: tuple[DamagedRecord, ...],
    *,
    state_dir: Path | None = None,
    digest: str = "",
) -> UndoPlan:
    damaged_paths = {path_key(dmg.relative_path) for dmg in damaged if dmg.relative_path}
    blocked_paths = set(damaged_paths)
    scheduled_removals: set[str] = set()
    virtual_state: VirtualState = {}
    items = tuple(
        inspect_undo_record(
            project_root,
            backups_dir,
            rec,
            blocked_paths=blocked_paths,
            damaged_paths=damaged_paths,
            scheduled_removals=scheduled_removals,
            virtual_state=virtual_state,
        )
        for rec in active
    )
    return UndoPlan(
        items=items,
        damaged=damaged,
        project_root=project_root,
        state_dir=state_dir,
        history_digest=digest,
    )
