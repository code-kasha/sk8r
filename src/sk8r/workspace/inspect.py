"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Carbon (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/workspace.md
"""

from __future__ import annotations

import stat
import tomllib
from pathlib import Path

from sk8r.core.errors import GitError, NotAGitRepositoryError, Sk8rError
from sk8r.core.git import CoreGit
from sk8r.core.paths import resolve_project_path
from sk8r.handoff.adapters.markdown import DEFAULT_HANDOFFS_REL, MarkdownHandoffStorage
from sk8r.workspace.manifest import load_workspace_manifest
from sk8r.workspace.models import (
    WorkspaceProjectSpec,
    WorkspaceProjectStatus,
    WorkspaceStatusReport,
)


def _read_project_handoffs_rel(project_dir: Path) -> str:
    cfg = project_dir / "sk8r.toml"
    if not cfg.exists():
        return DEFAULT_HANDOFFS_REL
    st = cfg.lstat()
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return DEFAULT_HANDOFFS_REL
    try:
        parsed = tomllib.loads(cfg.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return DEFAULT_HANDOFFS_REL
    project_tbl = parsed.get("project")
    if isinstance(project_tbl, dict):
        raw = project_tbl.get("handoffs")
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return DEFAULT_HANDOFFS_REL


def _count_open_handoffs_readonly(project_dir: Path) -> int:
    handoffs_rel = _read_project_handoffs_rel(project_dir)
    storage = MarkdownHandoffStorage(
        project_dir,
        handoffs_rel=handoffs_rel,
        state_dir=project_dir / ".sk8r-state",
        local_mode=False,
    )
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
            error=str(exc),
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
    except Sk8rError as exc:
        open_handoffs = 0
        error = error or str(exc)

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
