"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (Medium), GPT-6.3 Astra, Claude Opus 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from sk8r.core.errors import ConcurrentChangeError, SetupError, Sk8rError
from sk8r.core.paths import resolve_project_path
from sk8r.core.programs import find_program
from sk8r.core.safewrite.snapshot import FileSnapshot, sha256_bytes, snapshot_file
from sk8r.core.setup.models import PlannedAction, SetupContext
from sk8r.guard import check_guard
from sk8r.trucks.opencode.config import (
    ALT_PLUGIN_DIR,
    CONFIG_FILES,
    HOOK_COMMAND,
    PLUGIN_CONTENT,
    PLUGIN_DIR,
    PLUGIN_PATH,
    SKILL_CONTENT,
    SKILL_PATH,
    is_current_asset,
)
from sk8r.trucks.shared.promise import promise_lines

_PROMISE = promise_lines("OpenCode", checks_commands=False, blocks_without_hook=True)
_MAX_ASSET_BYTES = 1024 * 1024
_SETUP_HINT = "Review `sk8r --ext opencode setup plan --mode project`, then apply it."
_JSONC_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/')
_TRAILING_COMMA = re.compile(r",(?=\s*[}\]])")
_PLUGIN_ID_RE = re.compile(r"""(?:\b|['"])id['"]?\s*:\s*['"]sk8r['"]""")
_PLUGIN_EXTS = {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts"}


def _read_asset(root: Path, relative_path: str) -> tuple[FileSnapshot, bytes | None]:
    path = resolve_project_path(root, relative_path)
    snap = snapshot_file(path, include_hash=False)
    if not snap.exists:
        return snap, None
    with path.open("rb") as stream:
        data = stream.read(_MAX_ASSET_BYTES + 1)
    if len(data) > _MAX_ASSET_BYTES:
        raise SetupError(f"{relative_path} exceeds the OpenCode setup size limit.")
    checked = snapshot_file(path)
    if not snap.matches_metadata(checked) or sha256_bytes(data) != checked.sha256:
        raise ConcurrentChangeError(f"{relative_path} changed while it was being read. Run setup again.")
    return checked, data


def plan_opencode_setup(ctx: SetupContext) -> list[PlannedAction]:
    if ctx.mode == "local":
        return []
    plugin_snap, plugin = _read_asset(ctx.project_root, PLUGIN_PATH)
    skill_snap, skill = _read_asset(ctx.project_root, SKILL_PATH)
    plugin_current = is_current_asset(plugin, PLUGIN_CONTENT)
    skill_current = is_current_asset(skill, SKILL_CONTENT)
    files = (
        (
            "opencode.sk8r.js",
            PLUGIN_PATH,
            "Write the sk8r write-guard and session-context plugin for OpenCode",
            plugin_snap,
            plugin,
            plugin if plugin_current else PLUGIN_CONTENT,
            plugin_current,
            "Replace the existing plugin with the current sk8r template",
        ),
        (
            "opencode.SKILL.md",
            SKILL_PATH,
            "Write the sk8r workflow skill for OpenCode",
            skill_snap,
            skill,
            skill if skill_current else SKILL_CONTENT,
            skill_current,
            "Replace the existing skill with the current sk8r template",
        ),
    )
    return [
        PlannedAction(
            step_id=step_id,
            owner="opencode",
            description=description,
            kind="write_file",
            relative_path=path,
            content=desired,
            before_snapshot=snap,
            already_done=already_done,
            changes=(
                "Create file" if existing is None else update_note,
                *(_PROMISE if path == PLUGIN_PATH else ()),
            ),
        )
        for step_id, path, description, snap, existing, desired, already_done, update_note in files
    ]


def _finding(status: str, summary: str, path: str, fix_hint: str = _SETUP_HINT) -> dict[str, str]:
    return {"status": status, "group": status, "summary": summary, "path": path, "fix_hint": fix_hint}


def _check_hook_command(root: Path) -> dict[str, str] | None:
    hint = f"Install sk8r so `{HOOK_COMMAND} --check` works in the shell that starts OpenCode."
    executable = find_program(HOOK_COMMAND, project=root)
    if executable is None:
        return _finding(
            "broken",
            f"`{HOOK_COMMAND}` is not on PATH outside this project, and OpenCode needs it to check edits.",
            PLUGIN_PATH,
            hint,
        )
    try:
        probe = subprocess.run([executable, "--check"], capture_output=True, timeout=5, check=False)
        failure = "" if probe.returncode == 0 else f"exit code {probe.returncode}"
    except (OSError, subprocess.TimeoutExpired) as exc:
        failure = str(exc)
    if failure:
        return _finding("broken", f"`{HOOK_COMMAND} --check` failed: {failure}", PLUGIN_PATH, hint)
    return None


def _check_policy(root: Path) -> dict[str, str] | None:
    policy = check_guard(root)
    if policy.allowed:
        return None
    return _finding(
        "broken",
        f"The write guard policy is not ready: {policy.reason}",
        policy.agreement_path or "sk8r.toml",
        policy.next_step or "Commit valid sk8r.toml and agreement files.",
    )


def _parse_jsonc(data: bytes) -> Any:
    text = data.decode("utf-8-sig")
    stripped = _JSONC_TOKEN.sub(lambda match: match.group(0) if match.group(0).startswith('"') else "", text)
    return json.loads(_TRAILING_COMMA.sub("", stripped))


def _check_project_configs(root: Path) -> dict[str, str] | None:
    for rel in CONFIG_FILES:
        _, raw = _read_asset(root, rel)
        if raw is None:
            continue
        try:
            parsed = _parse_jsonc(raw)
        except (UnicodeDecodeError, ValueError) as exc:
            return _finding(
                "broken",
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
                return _finding(
                    "broken",
                    f"{rel} disables the sk8r plugin for OpenCode.",
                    rel,
                    f"Remove `-sk8r` or `-*` from `{key}` in {rel}.",
                )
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
            text = entry.read_bytes()[:_MAX_ASSET_BYTES].decode("utf-8", errors="ignore")
            if _PLUGIN_ID_RE.search(text):
                return _finding(
                    "broken",
                    f"{rel} also declares OpenCode plugin id `sk8r` and can shadow the guard.",
                    rel,
                    f"Remove or rename the duplicate `sk8r` plugin in {rel}.",
                )
    return None


def check_opencode_setup(context: dict[str, Any]) -> dict[str, str]:
    raw_root = context.get("project_root")
    if not isinstance(raw_root, (str, Path)):
        return _finding("broken", "Doctor did not supply a project root.", PLUGIN_PATH)
    root = Path(raw_root)
    try:
        _, plugin = _read_asset(root, PLUGIN_PATH)
        if plugin is None:
            return _finding("tidy", "The sk8r plugin for OpenCode is not installed.", PLUGIN_PATH)
        if not is_current_asset(plugin, PLUGIN_CONTENT):
            return _finding(
                "broken",
                "The sk8r plugin for OpenCode was changed from the expected template.",
                PLUGIN_PATH,
            )
        problem = _check_project_configs(root) or _check_hook_command(root) or _check_policy(root)
        if problem is not None:
            return problem
        _, skill = _read_asset(root, SKILL_PATH)
        if not is_current_asset(skill, SKILL_CONTENT):
            return _finding("tidy", "The sk8r skill for OpenCode is missing or out of date.", SKILL_PATH)
    except (Sk8rError, OSError) as exc:
        return _finding(
            "broken",
            f"Could not check the OpenCode setup: {exc}",
            PLUGIN_PATH,
            "Fix the file named in this message, then run Doctor again.",
        )
    return {"status": "ok"}
