"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from sk8r.core.paths import resolve_project_path
from sk8r.trucks.opencode.config import ALT_PLUGIN_DIR, CONFIG_FILES, PLUGIN_DIR, PLUGIN_PATH
from sk8r.trucks.shared.installed_files import MAX_FILE_BYTES, read_installed

_JSONC_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/')
_TRAILING_COMMA = re.compile(r",(?=\s*[}\]])")
_PLUGIN_ID_RE = re.compile(r"""(?:\b|['"])id['"]?\s*:\s*['"]sk8r['"]""")
_PLUGIN_EXTS = {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts"}


def _parse_jsonc(data: bytes) -> Any:
    text = data.decode("utf-8-sig")
    stripped = _JSONC_TOKEN.sub(lambda match: match.group(0) if match.group(0).startswith('"') else "", text)
    return json.loads(_TRAILING_COMMA.sub("", stripped))


def _find_disabling_config(root: Path) -> tuple[str, str, str] | None:
    for rel in CONFIG_FILES:
        _, raw = read_installed(root, rel)
        if raw is None:
            continue
        try:
            parsed = _parse_jsonc(raw)
        except (UnicodeDecodeError, ValueError) as exc:
            return (
                f"Could not parse {rel} to verify OpenCode plugin settings: {exc}",
                rel,
                f"Fix the JSON/JSONC syntax in {rel}, then run Doctor again.",
            )
        if not isinstance(parsed, dict):
            continue
        for key in ("plugins", "plugin"):
            entries = parsed.get(key)
            if isinstance(entries, list) and any(
                isinstance(item, str) and item.strip() in ("-sk8r", "-*") for item in entries
            ):
                return (
                    f"{rel} disables the sk8r plugin for OpenCode.",
                    rel,
                    f"Remove `-sk8r` or `-*` from `{key}` in {rel}.",
                )
    return None


def _find_shadowing_plugin(root: Path) -> tuple[str, str, str] | None:
    for folder_rel in (ALT_PLUGIN_DIR, PLUGIN_DIR):
        folder = resolve_project_path(root, folder_rel)
        if not folder.is_dir():
            continue
        for entry in sorted(folder.iterdir(), key=lambda item: item.name.casefold()):
            rel = f"{folder_rel}/{entry.name}"
            if rel.casefold() == PLUGIN_PATH.casefold() or entry.suffix.casefold() not in _PLUGIN_EXTS:
                continue
            if not entry.is_file() or entry.is_symlink():
                continue
            text = entry.read_bytes()[:MAX_FILE_BYTES].decode("utf-8", errors="ignore")
            if _PLUGIN_ID_RE.search(text):
                return (
                    f"{rel} also declares OpenCode plugin id `sk8r` and can shadow the guard.",
                    rel,
                    f"Remove or rename the duplicate `sk8r` plugin in {rel}.",
                )
    return None


def find_disabled_plugin(root: Path) -> tuple[str, str, str] | None:
    return _find_disabling_config(root) or _find_shadowing_plugin(root)
