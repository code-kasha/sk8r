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
from typing import Any

from sk8r.core.errors import Sk8rError, WorkspaceError
from sk8r.core.paths import resolve_project_path
from sk8r.workspace.models import (
    SUPPORTED_WORKSPACE_SCHEMA,
    WORKSPACE_MANIFEST_REL,
    WorkspaceManifest,
    WorkspaceProjectSpec,
)

_MAX_MANIFEST_BYTES = 131072


def _require_str(table: dict[str, Any], key: str, context: str, *, allow_empty: bool = False) -> str:
    raw = table.get(key)
    if not isinstance(raw, str):
        raise WorkspaceError(f"Workspace manifest `{context}.{key}` must be a string.")
    cleaned = raw.strip()
    if not allow_empty and not cleaned:
        raise WorkspaceError(f"Workspace manifest `{context}.{key}` must not be empty.")
    return cleaned


def _optional_str(table: dict[str, Any], key: str, default: str = "") -> str:
    raw = table.get(key, default)
    if not isinstance(raw, str):
        raise WorkspaceError(f"Workspace manifest field `{key}` must be a string.")
    return raw.strip()


def _redact_note(raw_note: str) -> tuple[str, bool]:
    if raw_note.lstrip().lower().startswith("private:"):
        return "", True
    return raw_note, False


def _parse_project_spec(
    workspace_root: Path,
    key: str,
    raw_entry: Any,
) -> WorkspaceProjectSpec:
    if not isinstance(raw_entry, dict):
        raise WorkspaceError(f"Workspace project `{key}` must be a TOML table.")
    name = _require_str(raw_entry, "name", f"projects.{key}")
    kind = _optional_str(raw_entry, "kind", "code") or "code"
    rel_path = _require_str(raw_entry, "path", f"projects.{key}")
    try:
        resolve_project_path(
            workspace_root,
            rel_path,
            allow_git_dir=False,
            check_target_symlink=True,
        )
    except Sk8rError as exc:
        raise WorkspaceError(
            f"Workspace project `{key}` has an unsafe path `{rel_path}`: {exc}"
        ) from exc
    state = _optional_str(raw_entry, "state", "active") or "active"
    upstream = _optional_str(raw_entry, "upstream", "")
    note, is_private = _redact_note(_optional_str(raw_entry, "note", ""))
    return WorkspaceProjectSpec(
        key=key,
        name=name,
        kind=kind,
        path=rel_path,
        state=state,
        upstream=upstream,
        note=note,
        is_private=is_private,
    )


def load_workspace_manifest(workspace_root: Path) -> WorkspaceManifest:
    root = Path(workspace_root).resolve(strict=False)
    if not root.is_dir():
        raise WorkspaceError(f"Workspace path is not an existing directory: {workspace_root}")
    try:
        manifest_path = resolve_project_path(
            root,
            WORKSPACE_MANIFEST_REL,
            allow_git_dir=False,
            check_target_symlink=True,
        )
    except Sk8rError as exc:
        raise WorkspaceError(f"Unsafe workspace manifest path: {exc}") from exc
    if not manifest_path.exists():
        raise WorkspaceError(f"Workspace manifest not found: {manifest_path}")
    st = manifest_path.lstat()
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise WorkspaceError(f"Workspace manifest must be a regular file: {manifest_path}")
    if st.st_size > _MAX_MANIFEST_BYTES:
        raise WorkspaceError(f"Workspace manifest exceeds {_MAX_MANIFEST_BYTES} bytes.")
    try:
        data = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise WorkspaceError(f"Failed to parse workspace manifest: {exc}") from exc

    schema = data.get("schema_version")
    if schema != SUPPORTED_WORKSPACE_SCHEMA:
        raise WorkspaceError(
            f"Unsupported workspace schema_version {schema!r}; expected {SUPPORTED_WORKSPACE_SCHEMA}."
        )
    ws_table = data.get("workspace")
    if not isinstance(ws_table, dict):
        raise WorkspaceError("Workspace manifest is missing `[workspace]` table.")
    ws_id = _require_str(ws_table, "id", "workspace")
    ws_name = _require_str(ws_table, "name", "workspace")
    host = _optional_str(ws_table, "host", "")

    raw_projects = data.get("projects", {})
    if not isinstance(raw_projects, dict):
        raise WorkspaceError("Workspace manifest `[projects]` must be a table.")
    projects = tuple(
        _parse_project_spec(root, str(key), entry)
        for key, entry in raw_projects.items()
    )
    return WorkspaceManifest(
        root=root,
        manifest_path=manifest_path,
        workspace_id=ws_id,
        workspace_name=ws_name,
        host=host,
        projects=projects,
    )
