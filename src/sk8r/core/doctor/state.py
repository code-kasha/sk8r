"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), Claude Opus 5.6, Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/doctor.md
"""

from __future__ import annotations

from pathlib import Path

from sk8r.core.doctor.models import DoctorFinding
from sk8r.core.errors import UndoError, UnsafePathError
from sk8r.core.paths import inspect_link_state
from sk8r.core.safewrite.lock import inspect_lock_file
from sk8r.core.undo.history import load_active_history, load_recorded_change_ids
from sk8r.core.undo.recovery import load_recovery_markers
from sk8r.core.undo.verify import safe_backup_path, verify_backup


def _probe_private_dir(path: Path, label: str) -> tuple[bool, list[DoctorFinding]]:
    try:
        if inspect_link_state(path):
            return False, [
                DoctorFinding(
                    "state.symlink",
                    "broken",
                    f"{label} is a link",
                    f"`{path}` is a symlink or reparse point, which sk8r refuses.",
                    path=str(path),
                )
            ]
    except UnsafePathError as exc:
        return False, [
            DoctorFinding("state.inaccessible", "broken", f"{label} is inaccessible", str(exc), path=str(path))
        ]
    if not path.exists():
        return False, []
    if not path.is_dir():
        return False, [
            DoctorFinding(
                "state.not_a_directory",
                "broken",
                f"{label} isn't a folder",
                f"`{path}` exists but isn't a directory.",
                path=str(path),
            )
        ]
    return True, []


def _check_locks(locks_dir: Path) -> list[DoctorFinding]:
    ok, dir_findings = _probe_private_dir(locks_dir, "Locks directory")
    if not ok:
        return dir_findings
    findings: list[DoctorFinding] = []
    try:
        lock_files = sorted(p for p in locks_dir.iterdir() if p.name.endswith(".lock"))
    except OSError as exc:
        return [
            DoctorFinding(
                "state.inaccessible",
                "broken",
                "Locks directory is unreadable",
                f"Can't list `{locks_dir}`: {exc}.",
                path=str(locks_dir),
            )
        ]
    for lock_file in lock_files:
        diag = inspect_lock_file(lock_file)
        state = str(diag.get("state", "unknown"))
        guidance = str(
            diag.get(
                "guidance",
                "Wait for any active sk8r command to finish; OS-managed locks release automatically on exit.",
            )
        )
        if state == "idle":
            continue
        if state == "symlink":
            findings.append(
                DoctorFinding(
                    "state.lock_symlink",
                    "broken",
                    "Workspace lockfile is a link",
                    f"Lockfile `{lock_file.name}` is a symlink or reparse point, which sk8r refuses.",
                    path=str(lock_file),
                    fix_hint=guidance,
                )
            )
            continue
        detail = f"Lockfile `{lock_file.name}` is present ({state})."
        if diag.get("pid") is not None:
            host = f" on `{diag['host']}`" if diag.get("host") else ""
            detail = f"Lockfile `{lock_file.name}` is present ({state}, pid {diag['pid']}{host})."
        findings.append(
            DoctorFinding(
                "state.lock_present",
                "tidy",
                "Workspace lockfile present",
                detail,
                path=str(lock_file),
                fix_hint=guidance,
            )
        )
    return findings


def _check_unfinished_and_recovery(
    unfinished_dir: Path,
    recorded_ids: set[str],
) -> list[DoctorFinding]:
    ok, dir_findings = _probe_private_dir(unfinished_dir, "Unfinished directory")
    if not ok:
        return dir_findings
    findings: list[DoctorFinding] = []
    try:
        parts = sorted(p for p in unfinished_dir.iterdir() if p.name.endswith(".part"))
    except OSError as exc:
        return [
            DoctorFinding(
                "state.inaccessible",
                "broken",
                "Unfinished directory is unreadable",
                f"Can't list `{unfinished_dir}`: {exc}.",
                path=str(unfinished_dir),
            )
        ]
    if parts:
        findings.append(
            DoctorFinding(
                "state.unfinished_writes",
                "tidy",
                "Unfinished preserved writes",
                f"{len(parts)} preserved unfinished write file(s) found in `{unfinished_dir}`.",
                path=str(unfinished_dir),
            )
        )
    try:
        markers, corrupt = load_recovery_markers(unfinished_dir, recorded_ids=recorded_ids)
    except UndoError as exc:
        findings.append(
            DoctorFinding(
                "state.inaccessible",
                "broken",
                "Unfinished directory is unreadable",
                str(exc),
                path=str(unfinished_dir),
            )
        )
        return findings
    except UnsafePathError as exc:
        findings.append(
            DoctorFinding(
                "state.symlink",
                "broken",
                "Recovery marker path is unsafe",
                str(exc),
                path=str(unfinished_dir),
            )
        )
        return findings
    for marker in markers:
        backup_hint = (
            f"Backup: `{marker.backup_path}`."
            if marker.backup_path
            else f"No prior-content backup for `{marker.kind}`."
        )
        findings.append(
            DoctorFinding(
                "undo.unresolved_recovery",
                "broken",
                "Unrecorded mutation requires recovery",
                f"`{marker.relative_path}` ({marker.kind}, `{marker.record_id}`) was updated on disk without an undo history record. {backup_hint}",
                path=marker.relative_path,
                fix_hint=f"Inspect `{marker.marker_path}` and verify `{marker.relative_path}`, then run `sk8r undo resolve --id {marker.record_id} --yes`.",
            )
        )
    for bad_path in corrupt:
        findings.append(
            DoctorFinding(
                "undo.unresolved_recovery",
                "broken",
                "Unreadable recovery marker",
                f"Recovery marker `{bad_path.name}` in `{unfinished_dir}` could not be parsed.",
                path=str(bad_path),
                fix_hint=f"Inspect `{bad_path}` manually before removing it.",
            )
        )
    return findings


def check_state_and_undo(state_dir: Path, *, quick: bool) -> list[DoctorFinding]:
    try:
        if inspect_link_state(state_dir):
            return [
                DoctorFinding(
                    "state.symlink",
                    "broken",
                    "State directory is a link",
                    f"`{state_dir}` is a symlink or reparse point, which sk8r refuses.",
                    path=str(state_dir),
                )
            ]
    except UnsafePathError as exc:
        return [
            DoctorFinding("state.inaccessible", "broken", "State directory is inaccessible", str(exc), path=str(state_dir))
        ]

    findings: list[DoctorFinding] = []
    findings.extend(_check_locks(state_dir / "locks"))

    undo_dir = state_dir / "undo"
    history_file = undo_dir / "history.jsonl"
    last_good_file = undo_dir / "history.last_good.jsonl"
    backups_dir = state_dir / "backups"

    recorded_ids: set[str] = set()
    try:
        if not inspect_link_state(undo_dir) and not inspect_link_state(history_file) and history_file.exists():
            recorded_ids = load_recorded_change_ids(history_file)
    except UnsafePathError:
        recorded_ids = set()

    findings.extend(_check_unfinished_and_recovery(state_dir / "unfinished", recorded_ids))
    if quick:
        return findings

    history_link = False
    backups_link = False
    for target_path, label in (
        (undo_dir, "Undo directory"),
        (history_file, "Undo history file"),
        (last_good_file, "Undo backup history file"),
        (backups_dir, "Undo backups directory"),
    ):
        try:
            is_link = inspect_link_state(target_path)
        except UnsafePathError as exc:
            backups_link = backups_link or target_path == backups_dir
            history_link = history_link or target_path != backups_dir
            findings.append(
                DoctorFinding("state.inaccessible", "broken", f"{label} is inaccessible", str(exc), path=str(target_path))
            )
            continue
        if is_link:
            backups_link = backups_link or target_path == backups_dir
            history_link = history_link or target_path != backups_dir
            findings.append(
                DoctorFinding(
                    "undo.symlink",
                    "broken",
                    f"{label} is a link",
                    f"`{target_path}` is a symlink or reparse point, which sk8r refuses.",
                    path=str(target_path),
                )
            )
    if history_link:
        return findings
    if not history_file.exists() and last_good_file.exists():
        findings.append(
            DoctorFinding(
                "undo.missing_history",
                "broken",
                "Missing undo history",
                "Active `history.jsonl` is missing while `history.last_good.jsonl` is present.",
                path=str(history_file),
            )
        )
        return findings
    if history_file.exists():
        active, damaged = load_active_history(history_file, last_good_file)
        if damaged:
            findings.append(
                DoctorFinding(
                    "undo.damaged_history",
                    "broken",
                    "Damaged undo history",
                    f"{len(damaged)} unreadable entry/entries in undo history.",
                    path=str(history_file),
                )
            )
        if not backups_link:
            for rec in active:
                if rec.kind in ("modified", "deleted") or (rec.kind == "appended" and not rec.is_bounded_append):
                    bpath = safe_backup_path(backups_dir, rec.backup_name)
                    ok, _, err = verify_backup(bpath, rec.before_sha256)
                    if not ok:
                        findings.append(
                            DoctorFinding(
                                "undo.backup_invalid",
                                "broken",
                                "Missing or corrupt undo backup",
                                f"Backup for `{rec.relative_path}` failed check ({err}).",
                                path=rec.relative_path,
                            )
                        )
    return findings
