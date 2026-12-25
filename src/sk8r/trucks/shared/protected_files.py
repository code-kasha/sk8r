"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Grok 4.5
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
from pathlib import Path

GUARD_FILES = (
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".claude/skills/sk8r/SKILL.md",
    ".agents/plugins/sk8r/plugin.json",
    ".agents/plugins/sk8r/hooks.json",
    ".agents/plugins/sk8r/skills/sk8r/SKILL.md",
    ".codex/hooks.json",
    ".codex/config.toml",
    ".agents/skills/sk8r-codex/SKILL.md",
    ".opencode/plugins/sk8r.js",
    ".opencode/skills/sk8r/SKILL.md",
    "opencode.json",
    "opencode.jsonc",
    ".opencode/opencode.json",
    ".opencode/opencode.jsonc",
)
_GUARD_FOLDERS = (".claude/skills/sk8r", ".agents/plugins/sk8r", ".agents/skills/sk8r-codex", ".codex")
_EXACT_NAMES = frozenset(name.casefold() for name in (*GUARD_FILES, *_GUARD_FOLDERS))


def is_same_file(path: Path, root: Path, relative_path: str) -> bool:
    try:
        return os.path.samefile(path, root.joinpath(*relative_path.split("/")))
    except (FileNotFoundError, NotADirectoryError):
        return False


def _is_opencode_guard_path(parts: list[str]) -> bool:
    if parts[-1] in ("opencode.json", "opencode.jsonc"):
        return True
    for index, part in enumerate(parts):
        rest = parts[index + 1 :]
        if part == ".opencode" and (rest[:1] in (["plugin"], ["plugins"]) or rest[:2] == ["skills", "sk8r"]):
            return True
    return False


def is_guard_path(relative_path: str) -> bool:
    key = relative_path.casefold()
    return (
        key in _EXACT_NAMES
        or key.startswith(tuple(f"{folder}/" for folder in _GUARD_FOLDERS))
        or _is_opencode_guard_path(key.split("/"))
    )


def is_guard_file(root: Path, relative_path: str, own_files: tuple[str, ...] = ()) -> bool:
    if is_guard_path(relative_path) or relative_path.casefold() in {name.casefold() for name in own_files}:
        return True
    path = root.joinpath(*relative_path.split("/"))
    return any(is_same_file(path, root, name) for name in (*GUARD_FILES, *own_files))
