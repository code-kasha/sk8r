"""
Written by: Gemini 4 Neon, GPT-6.3 Astra, Claude Opus 5.6
Reviewed by: Gemini Carbon (High), Claude Sonnet 5.6, Gemini Helium (High), Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-29
Docs: src/sk8r/docs/code/workspace.md
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sk8r.context.handoffs import collect_handoffs
from sk8r.context.models import ContextOmission, ContextOptions
from sk8r.context.records import collect_pulse
from sk8r.core.doctor.private_names import PrivacyRules, privacy_rules
from sk8r.core.errors import GitError, NotAGitRepositoryError, Sk8rError
from sk8r.core.git import CoreGit
from sk8r.core.paths import inspect_link_state, resolve_project_path
from sk8r.core.project import Project
from sk8r.core.settings import SettingsStore
from sk8r.handoff.adapters.markdown import DEFAULT_HANDOFFS_REL, MarkdownHandoffStorage
from sk8r.workspace.manifest import load_workspace_manifest
from sk8r.workspace.models import (
    WorkspaceProjectSpec,
    WorkspaceProjectStatus,
    WorkspaceStatusReport,
)


@dataclass(frozen=True)
class _ActiveRecords:
    mode: str = "project"
    next_step: str | None = None
    local_handoffs: int = 0
    error: str | None = None


def _read_active_records(project_dir: Path, *, is_private: bool) -> _ActiveRecords:
    try:
        project = Project.open(project_dir)
        loaded, mode, findings = project.inspect_settings()
        if loaded is None or any(f.group == "broken" for f in findings):
            summary = next((f.summary for f in findings if f.group == "broken"), "Check sk8r.toml.")
            return _ActiveRecords(mode=mode, error=f"Invalid settings. {summary}")
    except (OSError, Sk8rError):
        return _ActiveRecords(error="Could not inspect project settings.")

    options = ContextOptions(handoff_limit=0)
    omissions: list[ContextOmission] = []
    next_step: str | None = None
    if not is_private:
        rules = (
            PrivacyRules()
            if project.local_mode
            else privacy_rules(project.project_root, project.state_dir)
        )
        next_step = collect_pulse(
            project, str(loaded.get("project", "plan")), options, omissions, rules=rules
        ).next_step
    local_handoffs = 0
    if project.local_mode:
        brief = collect_handoffs(
            project,
            str(loaded.get("project", "handoffs")),
            False,
            options,
            omissions,
            rules=PrivacyRules(share_handoffs=True),
        )
        local_handoffs = brief.open_count or 0
    return _ActiveRecords(
        mode="local" if project.local_mode else "project",
        next_step=next_step,
        local_handoffs=local_handoffs,
        error=next((item.detail for item in omissions if item.reason == "error"), None),
    )


def _handoff_settings(project_dir: Path) -> tuple[str, bool]:
    cfg = project_dir / "sk8r.toml"
    try:
        if inspect_link_state(cfg) or not cfg.is_file():
            return DEFAULT_HANDOFFS_REL, False
        settings = SettingsStore().load(project_config_path=cfg)
    except (OSError, Sk8rError):
        return DEFAULT_HANDOFFS_REL, False
    return str(settings.get("project", "handoffs")), settings.get("project", "share_handoffs") is True


def _count_open_handoffs_readonly(project_dir: Path) -> int:
    handoffs_rel, share = _handoff_settings(project_dir)
    storage = MarkdownHandoffStorage(
        project_dir,
        handoffs_rel=handoffs_rel,
        state_dir=project_dir / ".sk8r-state",
        local_mode=False,
    )
    storage.set_share_handoffs(share)
    return storage.count_open()


def _inspect_project(
    workspace_root: Path,
    spec: WorkspaceProjectSpec,
    *,
    timeout_seconds: float,
) -> WorkspaceProjectStatus:
    try:
        project_dir = resolve_project_path(
            workspace_root,
            spec.path,
            allow_git_dir=False,
            check_target_symlink=True,
        )
    except Sk8rError as exc:
        return WorkspaceProjectStatus(
            key=spec.key,
            name=spec.name,
            kind=spec.kind,
            state=spec.state,
            path=spec.path,
            exists=False,
            is_git=False,
            branch=None,
            head_commit=None,
            is_clean=None,
            open_handoffs=0,
            note=spec.note,
            is_private=spec.is_private,
            error="Private project inspection failed." if spec.is_private else str(exc),
        )
    if not project_dir.is_dir():
        return WorkspaceProjectStatus(
            key=spec.key,
            name=spec.name,
            kind=spec.kind,
            state=spec.state,
            path=spec.path,
            exists=False,
            is_git=False,
            branch=None,
            head_commit=None,
            is_clean=None,
            open_handoffs=0,
            note=spec.note,
            is_private=spec.is_private,
        )

    is_git = False
    branch: str | None = None
    head_commit: str | None = None
    is_clean: bool | None = None
    error: str | None = None

    try:
        repo = CoreGit.discover(project_dir, timeout_seconds=timeout_seconds)
        is_git = True
        branch = repo.current_branch()
        head_commit = repo.head_commit()
        is_clean = repo.status().is_clean
    except NotAGitRepositoryError:
        is_git = False
    except GitError as exc:
        is_git = True
        error = str(exc)

    try:
        open_handoffs = _count_open_handoffs_readonly(project_dir)
    except (OSError, Sk8rError) as exc:
        open_handoffs = 0
        error = error or str(exc)

    try:
        records = _read_active_records(project_dir, is_private=spec.is_private)
    except (OSError, Sk8rError):
        records = _ActiveRecords(error="Could not inspect project records.")
    error = records.error or error
    if error and spec.is_private:
        error = "Private project inspection failed."
    elif records.error and records.mode == "local":
        error = "Local records inspection failed."

    return WorkspaceProjectStatus(
        key=spec.key,
        name=spec.name,
        kind=spec.kind,
        state=spec.state,
        path=spec.path,
        exists=True,
        is_git=is_git,
        branch=branch,
        head_commit=head_commit,
        is_clean=is_clean,
        open_handoffs=open_handoffs,
        note=spec.note,
        is_private=spec.is_private,
        error=error,
        records_mode=records.mode,
        next_step=records.next_step,
        local_handoffs=records.local_handoffs,
    )


def inspect_workspace_status(
    workspace_root: Path,
    *,
    timeout_seconds: float = 10.0,
) -> WorkspaceStatusReport:
    manifest = load_workspace_manifest(workspace_root)
    statuses = tuple(
        _inspect_project(manifest.root, spec, timeout_seconds=timeout_seconds)
        for spec in manifest.projects
    )
    return WorkspaceStatusReport(
        workspace_id=manifest.workspace_id,
        workspace_name=manifest.workspace_name,
        host=manifest.host,
        root=manifest.root,
        manifest_path=manifest.manifest_path,
        projects=statuses,
    )
