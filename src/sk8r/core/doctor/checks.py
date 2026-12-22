"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/doctor.md
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sk8r.core.doctor.models import DoctorFinding
from sk8r.core.errors import GitError, NotAGitRepositoryError, SettingsError, Sk8rError
from sk8r.core.git import CoreGit
from sk8r.core.paths import is_link_or_reparse, resolve_project_path
from sk8r.core.records.models import sanitize_display_text
from sk8r.core.records.pulse_format import (
    collect_pulse_warnings,
    parse_pulse_block,
    parse_task_statuses,
)
from sk8r.core.settings import LoadedSettings, SettingsStore
from sk8r.core.undo.history import load_active_history
from sk8r.core.undo.verify import safe_backup_path, verify_backup

MAX_DOCTOR_PLAN_BYTES = 262144


def check_git_repo(project_root: Path) -> tuple[CoreGit | None, list[DoctorFinding]]:
    try:
        repo = CoreGit.discover(project_root)
    except NotAGitRepositoryError as exc:
        return None, [
            DoctorFinding(
                "git.missing",
                "tidy",
                "Not a Git repository",
                str(exc),
                fix_hint="Run `git init` in the project folder to enable Git safety checks.",
            )
        ]
    except GitError as exc:
        return None, [DoctorFinding("git.error", "broken", "Git check failed", str(exc))]

    findings: list[DoctorFinding] = []
    if repo.has_commits() and repo.current_branch() is None:
        findings.append(
            DoctorFinding(
                "git.detached_head",
                "tidy",
                "Detached HEAD",
                "Repository HEAD is detached rather than on a local branch.",
                fix_hint="Switch to a local branch before making new commits.",
            )
        )
    return repo, findings


def check_settings_file(
    project_root: Path,
    state_dir: Path,
    settings: SettingsStore,
    *,
    user_defaults_path: Path | None = None,
    user_data: dict[str, Any] | None = None,
) -> tuple[LoadedSettings | None, str, list[DoctorFinding]]:
    project_cfg = project_root / "sk8r.toml"
    local_cfg = state_dir / "sk8r.toml"
    if is_link_or_reparse(project_cfg):
        return None, "project", [
            DoctorFinding(
                "config.symlink",
                "broken",
                "Config is a link",
                "`sk8r.toml` is a symlink or reparse point, which sk8r refuses.",
                path="sk8r.toml",
            )
        ]
    if project_cfg.exists():
        cfg_path, mode = project_cfg, "project"
    elif is_link_or_reparse(local_cfg):
        return None, "local", [
            DoctorFinding(
                "config.symlink",
                "broken",
                "Config is a link",
                "Local `sk8r.toml` is a symlink or reparse point, which sk8r refuses.",
                path=str(local_cfg),
            )
        ]
    elif local_cfg.exists():
        cfg_path, mode = local_cfg, "local"
    else:
        return None, "project", [
            DoctorFinding(
                "config.missing",
                "tidy",
                "Missing sk8r.toml",
                "This project has no `sk8r.toml` yet.",
                path="sk8r.toml",
                fix_hint="Run setup to create `sk8r.toml`.",
            )
        ]

    isolated_settings = SettingsStore(catalogue=settings.catalogue.clone())
    isolated_settings.register_many(settings.specs())
    try:
        loaded = isolated_settings.load(
            user_defaults_path=user_defaults_path,
            user_data=user_data,
            project_config_path=cfg_path,
        )
    except SettingsError as exc:
        return None, mode, [
            DoctorFinding("config.invalid", "broken", "Invalid sk8r.toml", str(exc), path="sk8r.toml")
        ]
    return loaded, str(loaded.get("project", "mode")), []


def check_records_readonly(
    project_root: Path,
    *,
    plan_file: str = "TODO.md",
    log_file: str = "log.md",
    mode: str = "project",
) -> list[DoctorFinding]:
    if mode == "local":
        return []
    findings: list[DoctorFinding] = []
    for rel, code, label in (
        (plan_file, "records.plan_missing", "plan file"),
        (log_file, "records.log_missing", "log file"),
    ):
        try:
            target = resolve_project_path(project_root, rel, allow_git_dir=False, check_target_symlink=True)
        except Sk8rError as exc:
            findings.append(DoctorFinding("records.unsafe_path", "broken", f"Unsafe {label} path", str(exc), path=rel))
            continue
        if not target.exists():
            findings.append(
                DoctorFinding(code, "tidy", f"Missing `{rel}`", f"Project {label} `{rel}` does not exist yet.", path=rel)
            )
            continue
        if rel == plan_file:
            try:
                with target.open("rb") as handle:
                    raw = handle.read(MAX_DOCTOR_PLAN_BYTES)
                text = raw.decode("utf-8", errors="replace")
            except OSError as exc:
                findings.append(
                    DoctorFinding("records.plan_unreadable", "broken", f"Unreadable `{rel}`", f"Can't read `{rel}`: {exc}.", path=rel)
                )
                continue
            found, in_prog, next_step, _ = parse_pulse_block(text)
            if not found:
                findings.append(
                    DoctorFinding(
                        "records.pulse_missing",
                        "tidy",
                        "Missing Pulse section",
                        f"`{rel}` has no `## Pulse` section at the top.",
                        path=rel,
                    )
                )
            else:
                clean_in_prog = tuple(sanitize_display_text(item) for item in in_prog)
                clean_next = sanitize_display_text(next_step) if next_step is not None else None
                for warn in collect_pulse_warnings(rel, clean_in_prog, clean_next, parse_task_statuses(text)):
                    findings.append(DoctorFinding(f"records.{warn.code}", "tidy", "Pulse drift warning", warn.message, path=rel))
    return findings


def check_state_and_undo(state_dir: Path, *, quick: bool) -> list[DoctorFinding]:
    findings: list[DoctorFinding] = []
    locks_dir = state_dir / "locks"
    if locks_dir.is_dir():
        for lock_file in sorted(locks_dir.glob("*.lock")):
            findings.append(
                DoctorFinding(
                    "state.lock_present",
                    "tidy",
                    "Workspace lockfile present",
                    f"Lockfile `{lock_file.name}` is present in state folder.",
                    path=str(lock_file),
                    fix_hint="Wait for any active sk8r command to finish, or remove a stale lockfile if nothing is running.",
                )
            )

    unfinished_dir = state_dir / "unfinished"
    if unfinished_dir.is_dir():
        parts = sorted(unfinished_dir.glob("*.part"))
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

    if quick:
        return findings

    undo_dir = state_dir / "undo"
    history_file = undo_dir / "history.jsonl"
    last_good_file = undo_dir / "history.last_good.jsonl"
    backups_dir = state_dir / "backups"
    history_link = False
    backups_link = False
    for target_path, label in (
        (history_file, "Undo history file"),
        (last_good_file, "Undo backup history file"),
        (backups_dir, "Undo backups directory"),
    ):
        if is_link_or_reparse(target_path):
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
