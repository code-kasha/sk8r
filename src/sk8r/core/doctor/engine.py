"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), Gemini Helium (Medium), Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/core/doctor.md
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sk8r.core.connection import CheckSpec, CoreConnection
from sk8r.core.doctor.checks import (
    check_git_repo,
    check_records_readonly,
    check_settings_file,
)
from sk8r.core.doctor.hooks import check_hooks
from sk8r.core.doctor.models import (
    VALID_DOCTOR_GROUPS,
    DoctorFinding,
    DoctorNote,
    DoctorReport,
    HookSpec,
)
from sk8r.core.doctor.private_files import (
    check_private_history,
    check_staged_private_files,
    check_tracked_private_files,
    check_unignored_private_files,
)
from sk8r.core.doctor.private_names import privacy_rules
from sk8r.core.doctor.state import check_state_and_undo
from sk8r.core.paths import resolve_state_dir
from sk8r.core.settings import SettingsStore


def _finding_from_extension_result(spec: CheckSpec, result: object) -> DoctorFinding | None:
    if not isinstance(result, dict):
        return DoctorFinding(
            code=spec.code,
            group="broken",
            title=spec.title,
            summary="Extension check returned an unexpected result shape.",
            owner=spec.owner or "extension",
        )
    raw_status = result.get("status")
    status = raw_status.strip().lower() if isinstance(raw_status, str) else ""
    if not status:
        return DoctorFinding(
            code=spec.code,
            group="broken",
            title=spec.title,
            summary="Extension check returned an empty or missing status.",
            owner=spec.owner or "extension",
        )
    if status in ("ok", "pass", "working"):
        return None
    raw_group = str(result.get("group", "broken" if status in ("broken", "error", "fail") else "tidy")).lower()
    group = raw_group if raw_group in VALID_DOCTOR_GROUPS else "tidy"
    summary = str(result.get("summary") or result.get("message") or spec.title)
    path_val = result.get("path")
    hint_val = result.get("fix_hint")
    return DoctorFinding(
        code=spec.code,
        group=group,
        title=spec.title,
        summary=summary,
        path=str(path_val) if isinstance(path_val, str) and path_val else None,
        fix_hint=str(hint_val) if isinstance(hint_val, str) and hint_val else None,
        owner=spec.owner or "extension",
    )


def _notes_from_extension_result(spec: CheckSpec, result: object) -> tuple[DoctorNote, ...]:
    raw = result.get("notes") if isinstance(result, dict) else None
    if not isinstance(raw, (list, tuple)):
        return ()
    return tuple(DoctorNote(spec.code, text) for text in raw if isinstance(text, str) and text.strip())


class Doctor:
    def __init__(
        self,
        project_root: Path,
        *,
        state_dir: Path | None = None,
        settings: SettingsStore | None = None,
        connection: CoreConnection | None = None,
        user_defaults_path: Path | None = None,
        user_data: dict[str, Any] | None = None,
        allow_shared_patterns: tuple[str, ...] = (),
        local_mode: bool = False,
    ) -> None:
        self.project_root = Path(project_root).resolve(strict=False)
        self.local_mode = local_mode
        self.state_dir = resolve_state_dir(self.project_root, state_dir=state_dir, local_mode=local_mode)
        self.settings = settings or (connection.settings if connection is not None else SettingsStore())
        self.connection = connection
        self._user_defaults_path = user_defaults_path
        self._user_data = user_data
        self._allow_shared_patterns = tuple(allow_shared_patterns)

    def run(
        self,
        *,
        quick: bool = False,
        hook_specs: Sequence[HookSpec] = (),
        allow_shared_patterns: tuple[str, ...] | None = None,
    ) -> DoctorReport:
        patterns = self._allow_shared_patterns if allow_shared_patterns is None else tuple(allow_shared_patterns)
        findings: list[DoctorFinding] = []
        checks_run: list[str] = []
        notes: list[DoctorNote] = []

        checks_run.append("git.repo")
        repo, git_findings = check_git_repo(self.project_root)
        findings.extend(git_findings)

        checks_run.append("config.settings")
        loaded, mode, cfg_findings = check_settings_file(
            self.project_root,
            self.state_dir,
            self.settings,
            user_defaults_path=self._user_defaults_path,
            user_data=self._user_data,
            local_mode=self.local_mode,
        )
        findings.extend(cfg_findings)

        plan_file = str(loaded.get("project", "plan")) if loaded is not None else "TODO.md"
        log_file = str(loaded.get("project", "log")) if loaded is not None else "log.md"
        share_handoffs = loaded is not None and bool(loaded.get("project", "share_handoffs"))
        effective_mode = (
            "local"
            if self.local_mode
            else ("local" if mode == "local" and not (self.project_root / "sk8r.toml").exists() else "project")
        )
        record_read_rules = privacy_rules(
            self.project_root,
            self.state_dir,
            allow_shared_patterns=(),
            share_handoffs=False,
        )
        checks_run.append("records.readonly")
        findings.extend(
            check_records_readonly(
                self.project_root,
                plan_file=plan_file,
                log_file=log_file,
                mode=effective_mode,
                rules=record_read_rules,
            )
        )

        if repo is not None:
            rules = privacy_rules(
                repo.info.root,
                self.state_dir,
                allow_shared_patterns=patterns,
                share_handoffs=share_handoffs,
            )
            status = repo.status()
            checks_run.extend(("private.staged", "private.unignored"))
            findings.extend(check_staged_private_files(status, rules))
            findings.extend(check_unignored_private_files(status, rules))
            if not quick:
                tracked = repo.ls_files()
                checks_run.extend(("private.tracked", "private.history"))
                findings.extend(check_tracked_private_files(tracked, rules))
                findings.extend(check_private_history(repo, tracked, rules))

        checks_run.append("hooks.status")
        hook_statuses, hook_findings = check_hooks(hook_specs)
        findings.extend(hook_findings)

        checks_run.append("state.undo")
        findings.extend(check_state_and_undo(self.state_dir, quick=quick))

        if not quick and self.connection is not None:
            checks_run.append("extensions.failures")
            for failure in self.connection.failures():
                findings.append(
                    DoctorFinding(
                        code="extension.failure",
                        group="broken",
                        title=f"Extension `{failure.name}` failed during `{failure.stage}`",
                        summary=failure.reason,
                        owner=failure.name or "extension",
                    )
                )
            context: dict[str, Any] = {
                "project_root": self.project_root,
                "state_dir": self.state_dir,
                "quick": quick,
                "mode": mode,
            }
            for spec in self.connection.checks():
                checks_run.append(spec.code)
                try:
                    raw_res = spec.run(dict(context))
                except Exception as exc:
                    reason = str(exc) or type(exc).__name__
                    findings.append(
                        DoctorFinding(
                            code=spec.code,
                            group="broken",
                            title=spec.title,
                            summary=f"Extension check `{spec.code}` failed: {reason}",
                            owner=spec.owner or "extension",
                        )
                    )
                    continue
                notes.extend(_notes_from_extension_result(spec, raw_res))
                finding = _finding_from_extension_result(spec, raw_res)
                if finding is not None:
                    findings.append(finding)

        return DoctorReport(
            project_root=self.project_root,
            state_dir=self.state_dir,
            quick=quick,
            findings=tuple(findings),
            hook_states=tuple(hook_statuses),
            checks_run=tuple(checks_run),
            notes=tuple(notes),
        )
