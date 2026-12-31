"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Carbon (High)
Date: 2026-12-29
Docs: src/sk8r/docs/code/workspace.md
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

WORKSPACE_MANIFEST_REL = ".workspace/workspace.toml"
SUPPORTED_WORKSPACE_SCHEMA = 1


@dataclass(frozen=True)
class WorkspaceProjectSpec:
    key: str
    name: str
    kind: str
    path: str
    state: str
    upstream: str
    note: str
    is_private: bool


@dataclass(frozen=True)
class WorkspaceManifest:
    root: Path
    manifest_path: Path
    workspace_id: str
    workspace_name: str
    host: str
    projects: tuple[WorkspaceProjectSpec, ...]


@dataclass(frozen=True)
class WorkspaceProjectStatus:
    key: str
    name: str
    kind: str
    state: str
    path: str
    exists: bool
    is_git: bool
    branch: str | None
    head_commit: str | None
    is_clean: bool | None
    open_handoffs: int
    note: str
    is_private: bool
    error: str | None = None
    records_mode: str = "project"
    next_step: str | None = None
    local_handoffs: int = 0


@dataclass(frozen=True)
class WorkspaceStatusReport:
    workspace_id: str
    workspace_name: str
    host: str
    root: Path
    manifest_path: Path
    projects: tuple[WorkspaceProjectStatus, ...]
