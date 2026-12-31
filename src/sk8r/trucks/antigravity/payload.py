"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: GPT-6.3 Astra, Claude Opus 5.5, Gemini Carbon (High), Gemini Helium (High), Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/antigravity.md
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sk8r.core.errors import UnsafePathError
from sk8r.trucks.shared.events import _PathDiagnostic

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
        raise _PathDiagnostic("Antigravity did not report an absolute folder.", message_id="guard.unsafe_target", details={"recovery": "cwd"})
    return folder if folder.is_dir() else None


def find_hook_cwd(payload: dict[str, Any]) -> Path | None:
    return _absolute_folder(payload.get("cwd"))


def find_command_cwd(payload: dict[str, Any]) -> Path | None:
    call = payload.get("toolCall")
    args = call.get("args") if isinstance(call, dict) else None
    if isinstance(args, dict) and "Cwd" in args and args["Cwd"] is not None:
        raw = args["Cwd"]
        if not isinstance(raw, str) or not raw.strip():
            return None
        folder = Path(raw)
        return folder if folder.is_absolute() and folder.is_dir() else None
    try:
        return find_hook_cwd(payload)
    except UnsafePathError:
        return None


def extract_command_line(payload: dict[str, Any]) -> str | None:
    call = payload.get("toolCall")
    args = call.get("args") if isinstance(call, dict) else None
    value = args.get("CommandLine") if isinstance(args, dict) else None
    return value if isinstance(value, str) else None


def find_hook_folder(payload: dict[str, Any]) -> Path | None:
    cwd = find_hook_cwd(payload)
    if cwd is not None:
        return cwd
    raw = payload.get("workspacePaths")
    listed = [_absolute_folder(item) for item in raw] if isinstance(raw, list) else []
    folders = [folder for folder in listed if folder is not None]
    return next((folder for folder in folders if (folder / "sk8r.toml").is_file()), folders[0] if folders else None)


def extract_target_paths(tool_args: dict[str, Any]) -> tuple[str, ...]:
    raw_values: list[str] = []
    for key in _PATH_ARG_KEYS:
        if key not in tool_args:
            continue
        value = tool_args[key]
        if not isinstance(value, str) or not value.strip():
            raise _PathDiagnostic(
                f"Tool argument `{key}` must be a non-empty path string.",
                message_id="guard.unsafe_target",
            )
        raw_values.append(value if Path(value).is_absolute() else value.replace("\\", "/"))
    return tuple(dict.fromkeys(raw_values))
