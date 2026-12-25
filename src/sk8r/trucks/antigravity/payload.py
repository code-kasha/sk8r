"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Claude Opus 5.5, Gemini Carbon (High), Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/antigravity.md
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sk8r.core.errors import UnsafePathError

_PATH_ARG_KEYS = (
    "Path",
    "TargetFile",
    "AbsolutePath",
    "path",
    "target_file",
    "file_path",
    "targetPath",
)


def _absolute_folder(raw: object) -> Path | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    folder = Path(raw)
    if not folder.is_absolute():
        raise UnsafePathError("Antigravity did not report an absolute folder.")
    return folder if folder.is_dir() else None


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve(strict=False).relative_to(parent.resolve(strict=False))
    except ValueError:
        return False
    return True


def _walk_up_for_marker(start: Path, marker: str, *, stop_at: Path | None = None) -> Path | None:
    current = start.resolve(strict=False)
    bound = stop_at.resolve(strict=False) if stop_at is not None else None
    for candidate in (current, *current.parents):
        if (candidate / marker).exists():
            return candidate
        if bound is not None and candidate == bound:
            break
    return None


def resolve_hook_project_root(payload: dict[str, Any]) -> Path | None:
    workspaces: list[Path] = []
    raw_ws = payload.get("workspacePaths")
    if isinstance(raw_ws, list):
        for item in raw_ws:
            if (folder := _absolute_folder(item)) is not None:
                workspaces.append(folder.resolve(strict=False))

    raw_cwd = find_hook_cwd(payload)
    cwd_path = None if raw_cwd is None else raw_cwd.resolve(strict=False)

    if cwd_path is not None:
        containing_ws = next((ws for ws in workspaces if _is_within(cwd_path, ws)), None)
        found = _walk_up_for_marker(cwd_path, "sk8r.toml", stop_at=containing_ws)
        if found is not None:
            return found
        if containing_ws is not None:
            return containing_ws
        git_root = _walk_up_for_marker(cwd_path, ".git")
        if git_root is not None:
            return git_root

    for ws in workspaces:
        if (ws / "sk8r.toml").is_file():
            return ws
    if workspaces:
        return workspaces[0]
    return cwd_path


def find_hook_cwd(payload: dict[str, Any]) -> Path | None:
    return _absolute_folder(payload.get("cwd"))


def extract_target_paths(tool_args: dict[str, Any]) -> tuple[str, ...]:
    raw_values: list[str] = []
    for key in _PATH_ARG_KEYS:
        if key not in tool_args:
            continue
        value = tool_args[key]
        if not isinstance(value, str) or not value.strip():
            raise UnsafePathError(f"Tool argument `{key}` must be a non-empty path string.")
        clean = value.strip()
        raw_values.append(clean if Path(clean).is_absolute() else clean.replace("\\", "/"))
    return tuple(dict.fromkeys(raw_values))
