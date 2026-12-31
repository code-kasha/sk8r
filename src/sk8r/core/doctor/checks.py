"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/core/doctor.md
"""

from __future__ import annotations

import stat
from pathlib import Path
from typing import Any

from sk8r.core.doctor.models import DoctorFinding
from sk8r.core.doctor.private_names import PrivacyRules, is_private_project_path
from sk8r.core.errors import GitError, NotAGitRepositoryError, SettingsError, Sk8rError
from sk8r.core.git import CoreGit
from sk8r.core.paths import is_link_or_reparse, resolve_project_path
from sk8r.core.records.models import sanitize_display_text
from sk8r.core.records.pulse_format import (
    collect_pulse_warnings,
    is_utf8_text,
    parse_pulse_block,
    parse_task_statuses,
)
from sk8r.core.settings import LoadedSettings, SettingsStore
from sk8r.core.settings.validate import _policy_repair, read_toml_file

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


def _settings_summary(error: SettingsError, settings: SettingsStore) -> str:
    known = {"schema_version", "messages", "agents", "teammates"}
    for spec in settings.specs():
        known.update((spec.section, spec.full_key))
    names = sorted(name for name in known if any(p.startswith(f"`{name}`:") for p in error.problems))
    if names:
        return "Check these settings in the configuration file: " + ", ".join(names) + "."
    if error.message_id == "core.05c":
        return "Check configuration file access."
    if error.message_id in ("core.05d", "core.05e"):
        return "Check UTF-8 encoding and TOML syntax."
    return "Check the configuration for unknown or unsupported settings."


def check_settings_file(
    project_root: Path,
    state_dir: Path,
    settings: SettingsStore,
    *,
    user_defaults_path: Path | None = None,
    user_data: dict[str, Any] | None = None,
    local_mode: bool = False,
) -> tuple[LoadedSettings | None, str, list[DoctorFinding]]:
    project_cfg = project_root / "sk8r.toml"
    local_cfg = state_dir / "sk8r.toml"
    candidates = (
        ((local_cfg, "local", "local sk8r.toml"), (project_cfg, "project", "sk8r.toml"))
        if local_mode
        else ((project_cfg, "project", "sk8r.toml"), (local_cfg, "local", "local sk8r.toml"))
    )
    cfg_path: Path | None = None
    cfg_label = "sk8r.toml"
    mode = "local" if local_mode else "project"
    for cand_path, cand_mode, label in candidates:
        if is_link_or_reparse(cand_path):
            return None, cand_mode, [
                DoctorFinding(
                    "config.symlink",
                    "broken",
                    "Config is a link",
                    f"`{label}` is a symlink or reparse point, which sk8r refuses.",
                    path=label,
                )
            ]
        if cand_path.exists():
            cfg_path, mode, cfg_label = cand_path, cand_mode, label
            break
    isolated_settings = SettingsStore(catalogue=settings.catalogue.clone())
    isolated_settings.register_many(settings.specs())
    if cfg_path is None:
        missing_finding = DoctorFinding(
            "config.missing",
            "tidy",
            "Missing sk8r.toml",
            "This project has no `sk8r.toml` yet.",
            path="sk8r.toml",
            fix_hint="Run setup to create `sk8r.toml`.",
        )
        try:
            loaded = isolated_settings.load(
                user_defaults_path=user_defaults_path,
                user_data=user_data,
                project_config_path=None,
            )
        except SettingsError as exc:
            return None, mode, [
                DoctorFinding("config.invalid", "broken", "Invalid user defaults", _settings_summary(exc, settings)),
                missing_finding,
            ]
        return loaded, mode, [missing_finding]

    try:
        data = read_toml_file(cfg_path, isolated_settings.catalogue)
        loaded = isolated_settings.load(
            user_defaults_path=user_defaults_path,
            user_data=user_data,
            project_data=data,
        )
    except SettingsError as exc:
        return None, mode, [
            DoctorFinding("config.invalid", "broken", "Invalid sk8r.toml", _settings_summary(exc, settings), path=cfg_label)
        ]
    if "agents" in data or "teammates" in data:
        repair = _policy_repair(data)
        if repair is not None:
            return loaded, str(loaded.get("project", "mode")), [
                DoctorFinding("config.invalid", "broken", "Invalid agent policy", repair.value, path=cfg_label)
            ]
    return loaded, str(loaded.get("project", "mode")), []


def check_records_readonly(
    project_root: Path,
    *,
    plan_file: str = "TODO.md",
    log_file: str = "log.md",
    mode: str = "project",
    rules: PrivacyRules | None = None,
) -> list[DoctorFinding]:
    if mode == "local":
        return []
    findings: list[DoctorFinding] = []
    for rel, code, label in (
        (plan_file, "records.plan_missing", "plan file"),
        (log_file, "records.log_missing", "log file"),
    ):
        if is_private_project_path(project_root, rel, rules=rules, allow_git_dir=False):
            findings.append(
                DoctorFinding(
                    "records.private_path",
                    "broken",
                    f"Private {label} path",
                    f"Refused to inspect private-looking {label} path.",
                    path=None,
                    fix_hint=(
                        "Point `[project]` in `sk8r.toml` at a non-private path, "
                        "or use local mode (`sk8r setup plan --mode local`) for private notes."
                    ),
                )
            )
            continue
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
        try:
            st = target.lstat()
        except OSError as exc:
            err_code = "records.plan_unreadable" if label == "plan file" else "records.log_unreadable"
            findings.append(
                DoctorFinding(err_code, "broken", f"Unreadable `{rel}`", f"Can't inspect `{rel}`: {exc}.", path=rel)
            )
            continue
        if not stat.S_ISREG(st.st_mode):
            findings.append(
                DoctorFinding(
                    "records.non_regular",
                    "broken",
                    f"Non-regular {label}",
                    f"Configured {label} `{rel}` is not a regular file.",
                    path=rel,
                )
            )
            continue
        if label == "plan file":
            try:
                with target.open("rb") as handle:
                    raw = handle.read(MAX_DOCTOR_PLAN_BYTES)
                text = raw.decode("utf-8", errors="replace")
            except OSError as exc:
                findings.append(
                    DoctorFinding("records.plan_unreadable", "broken", f"Unreadable `{rel}`", f"Can't read `{rel}`: {exc}.", path=rel)
                )
                continue
            if not is_utf8_text(raw, complete=len(raw) < MAX_DOCTOR_PLAN_BYTES):
                findings.append(
                    DoctorFinding(
                        "records.plan_unreadable",
                        "broken",
                        f"Unreadable `{rel}`",
                        f"`{rel}` isn't UTF-8 text, so sk8r can't read or update it.",
                        path=rel,
                        fix_hint=f"Open `{rel}` in your editor and save it as UTF-8.",
                    )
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
