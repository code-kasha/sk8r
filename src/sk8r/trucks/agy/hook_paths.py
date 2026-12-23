"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Claude Opus 5.5, Gemini Carbon (High), Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/trucks/agy.md
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sk8r.core.errors import UnsafePathError
from sk8r.core.paths import assert_no_links_within, resolve_project_path

_PATH_ARG_KEYS = (
    "Path",
    "TargetFile",
    "AbsolutePath",
    "path",
    "target_file",
    "file_path",
    "targetPath",
)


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
            if isinstance(item, str) and item.strip():
                ws_path = Path(item)
                if ws_path.is_dir():
                    workspaces.append(ws_path.resolve(strict=False))

    cwd_path: Path | None = None
    raw_cwd = payload.get("cwd")
    if isinstance(raw_cwd, str) and raw_cwd.strip():
        candidate = Path(raw_cwd)
        if candidate.is_dir():
            cwd_path = candidate.resolve(strict=False)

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


def _is_internal_loop_alias(candidate: Path, resolved_root: Path) -> bool:
    if candidate == resolved_root:
        return False
    try:
        candidate.relative_to(resolved_root)
    except ValueError:
        return False
    return True


def collect_raw_root_aliases(payload: dict[str, Any], project_root: Path) -> tuple[Path, ...]:
    resolved_root = project_root.resolve(strict=False)
    aliases: list[Path] = []
    raw_ws = payload.get("workspacePaths")
    if isinstance(raw_ws, list):
        for item in raw_ws:
            if isinstance(item, str) and item.strip():
                candidate = Path(item)
                if (
                    candidate.resolve(strict=False) == resolved_root
                    and not _is_internal_loop_alias(candidate, resolved_root)
                    and candidate not in aliases
                ):
                    aliases.append(candidate)
    raw_cwd = payload.get("cwd")
    if isinstance(raw_cwd, str) and raw_cwd.strip():
        candidate = Path(raw_cwd)
        if (
            candidate.resolve(strict=False) == resolved_root
            and not _is_internal_loop_alias(candidate, resolved_root)
            and candidate not in aliases
        ):
            aliases.append(candidate)
    return tuple(aliases)


def _rebase_cwd_onto_resolved_root(cwd: Path, resolved_root: Path) -> Path:
    for ancestor in (cwd, *cwd.parents):
        if ancestor.resolve(strict=False) == resolved_root and not _is_internal_loop_alias(
            ancestor, resolved_root
        ):
            return resolved_root / cwd.relative_to(ancestor)
    raise UnsafePathError(
        "Relative target path cannot be verified when cwd does not share a safe root with the project."
    )


def _normalize_single_target(
    raw_value: str,
    project_root: Path,
    cwd: Path | None,
    raw_roots: tuple[Path, ...] = (),
) -> str:
    if "\x00" in raw_value:
        raise UnsafePathError("Target path contains a NUL byte.")
    resolved_root = project_root.resolve(strict=False)
    candidate = Path(raw_value)
    if candidate.is_absolute():
        raw_target = candidate
    else:
        if cwd is not None and not _is_within(cwd, resolved_root):
            raise UnsafePathError(
                "Relative target path cannot be verified when cwd is outside the project root."
            )
        base = _rebase_cwd_onto_resolved_root(cwd, resolved_root) if cwd is not None else resolved_root
        raw_target = base / Path(raw_value.replace("\\", "/"))

    try:
        resolved_rel = raw_target.resolve(strict=False).relative_to(resolved_root).as_posix()
    except ValueError as exc:
        raise UnsafePathError(f"Target path `{raw_value}` escapes the project root.") from exc

    if not candidate.is_absolute():
        assert_no_links_within(resolved_root, raw_target, check_target=True)
    else:
        lexical_rel: Path | None = None
        for root_option in (resolved_root, project_root, *raw_roots):
            try:
                lexical_rel = candidate.relative_to(root_option)
                break
            except ValueError:
                continue
        if lexical_rel is None:
            raise UnsafePathError(
                f"Absolute target `{raw_value}` could not be verified lexically inside the project root."
            )
        assert_no_links_within(resolved_root, resolved_root / lexical_rel, check_target=True)
    resolve_project_path(resolved_root, resolved_rel, check_target_symlink=True)
    return resolved_rel


def extract_target_path(
    tool_args: dict[str, Any],
    project_root: Path,
    *,
    cwd: Path | None = None,
    raw_roots: tuple[Path, ...] = (),
) -> str | None:
    raw_values: list[str] = []
    for key in _PATH_ARG_KEYS:
        if key not in tool_args:
            continue
        val = tool_args.get(key)
        if not isinstance(val, str) or not val.strip():
            raise UnsafePathError(f"Tool argument `{key}` must be a non-empty path string.")
        raw_values.append(val.strip())

    if not raw_values:
        return None

    normalized = {_normalize_single_target(val, project_root, cwd, raw_roots) for val in raw_values}
    if len(normalized) > 1:
        raise UnsafePathError("Conflicting target paths in tool arguments.")
    return next(iter(normalized))
