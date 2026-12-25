"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Claude Opus 5.5, Gemini Carbon (High), Gemini Helium (Medium)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/antigravity.md
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from sk8r.core.errors import SymlinkRefusedError, UnsafePathError
from sk8r.core.paths import assert_no_links_within, inspect_link_state
from sk8r.core.programs import find_program
from sk8r.core.safewrite.snapshot import snapshot_file
from sk8r.core.setup.models import PlannedAction, SetupContext
from sk8r.guard import check_guard
from sk8r.trucks.antigravity.config import (
    HOOK_COMMAND,
    PLUGIN_HOOKS_REL,
    PLUGIN_MANIFEST_REL,
    PLUGIN_REL_DIR,
    PLUGIN_SKILL_REL,
    WRITE_TOOL_MATCHER,
    expected_plugin_files,
)
from sk8r.trucks.shared.promise import promise_lines

_PROMISE = promise_lines("Antigravity", checks_commands=False, blocks_without_hook=False)
_FIX_SETUP_HINT = "Run `sk8r --ext antigravity setup plan` and `sk8r --ext antigravity setup apply`."


def _is_current(data: bytes | None, expected: bytes) -> bool:
    return data is not None and data.replace(b"\r\n", b"\n") == expected


def plan_antigravity_setup(ctx: SetupContext) -> list[PlannedAction]:
    if ctx.mode == "local":
        return []

    actions: list[PlannedAction] = []
    for rel_path, desired_bytes, description in expected_plugin_files():
        dest = ctx.project_root.joinpath(*rel_path.split("/"))
        assert_no_links_within(ctx.project_root, dest, check_target=True)
        snap = snapshot_file(dest)
        existing: bytes | None = None
        if dest.is_file():
            try:
                existing = dest.read_bytes()
            except OSError:
                existing = None
        already_done = _is_current(existing, desired_bytes)
        change_note = "Up to date" if already_done else ("Update file" if snap.exists else "Create file")
        actions.append(
            PlannedAction(
                step_id=f"antigravity.{Path(rel_path).name}",
                owner="antigravity",
                description=description,
                kind="write_file",
                relative_path=rel_path,
                local_state=False,
                content=existing if already_done else desired_bytes,
                before_snapshot=snap,
                already_done=already_done,
                changes=(change_note, *(_PROMISE if rel_path == PLUGIN_HOOKS_REL else ())),
            )
        )
    return actions


def _check_plugin_links(project_root: Path) -> dict[str, Any] | None:
    rel_paths = (
        ".agents",
        ".agents/plugins",
        PLUGIN_REL_DIR,
        PLUGIN_MANIFEST_REL,
        PLUGIN_HOOKS_REL,
        ".agents/plugins/sk8r/skills",
        ".agents/plugins/sk8r/skills/sk8r",
        PLUGIN_SKILL_REL,
    )
    for rel in rel_paths:
        target = project_root.joinpath(*rel.split("/"))
        try:
            is_link = inspect_link_state(target)
        except UnsafePathError as exc:
            return {
                "status": "broken",
                "group": "broken",
                "summary": f"Antigravity plugin path is inaccessible: {exc}",
                "path": rel,
                "fix_hint": "Check permissions on `.agents/plugins/sk8r`.",
            }
        if is_link:
            return {
                "status": "broken",
                "group": "broken",
                "summary": "Antigravity plugin path is a symlink or reparse point.",
                "path": rel,
                "fix_hint": f"Remove the link, then {_FIX_SETUP_HINT[0].lower()}{_FIX_SETUP_HINT[1:]}",
            }
    return None


def check_antigravity_plugin(context: dict[str, Any]) -> dict[str, Any]:
    raw_root = context.get("project_root")
    if not isinstance(raw_root, (Path, str)):
        return {"status": "broken", "group": "broken", "summary": "Missing project_root in Doctor context."}
    project_root = raw_root if isinstance(raw_root, Path) else Path(raw_root)

    link_issue = _check_plugin_links(project_root)
    if link_issue is not None:
        return link_issue

    expected = expected_plugin_files()
    missing = [
        rel
        for rel, _, _ in expected
        if not project_root.joinpath(*rel.split("/")).is_file()
    ]
    if missing:
        return {
            "status": "tidy",
            "group": "tidy",
            "summary": f"Antigravity sk8r plugin is not fully installed (missing: {', '.join(missing)}).",
            "path": PLUGIN_REL_DIR,
            "fix_hint": _FIX_SETUP_HINT,
        }

    for rel, desired_bytes, _ in expected:
        target = project_root.joinpath(*rel.split("/"))
        try:
            assert_no_links_within(project_root, target, check_target=True)
            actual = target.read_bytes()
        except (SymlinkRefusedError, UnsafePathError, OSError) as exc:
            return {
                "status": "broken",
                "group": "broken",
                "summary": f"Antigravity plugin file `{rel}` could not be read safely: {exc}",
                "path": rel,
                "fix_hint": _FIX_SETUP_HINT,
            }
        if not _is_current(actual, desired_bytes):
            return {
                "status": "broken",
                "group": "broken",
                "summary": (
                    f"Antigravity plugin file `{rel}` does not match the expected sk8r template "
                    "(modified, disabled, or replaced)."
                ),
                "path": rel,
                "fix_hint": _FIX_SETUP_HINT,
            }

    hook_exe = find_program(HOOK_COMMAND, project=project_root)
    if hook_exe is None:
        return {
            "status": "broken",
            "group": "broken",
            "summary": f"`{HOOK_COMMAND}` is not on PATH outside this project, and Antigravity hooks.json needs it.",
            "path": PLUGIN_HOOKS_REL,
            "fix_hint": f"Install `sk8r` (e.g. `uv tool install sk8r` or `pip install sk8r`) so `{HOOK_COMMAND}` is on PATH.",
        }
    try:
        probe = subprocess.run(
            [hook_exe, "--check"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "status": "broken",
            "group": "broken",
            "summary": f"Failed to launch `{HOOK_COMMAND}` for Antigravity hooks.json: {exc}",
            "path": PLUGIN_HOOKS_REL,
            "fix_hint": f"Reinstall `sk8r` so `{HOOK_COMMAND} --check` succeeds.",
        }
    if probe.returncode != 0:
        return {
            "status": "broken",
            "group": "broken",
            "summary": f"`{HOOK_COMMAND} --check` failed (hooks would fail open).",
            "path": PLUGIN_HOOKS_REL,
            "fix_hint": f"Reinstall `sk8r` so `{HOOK_COMMAND} --check` exits 0.",
        }

    policy_check = check_guard(project_root, model=None, target_path=None)
    if not policy_check.allowed:
        return {
            "status": "broken",
            "group": "broken",
            "summary": f"Antigravity write guard policy is not ready: {policy_check.reason}",
            "path": policy_check.agreement_path or "sk8r.toml",
            "fix_hint": policy_check.next_step or "Commit valid `sk8r.toml` and agreement files before running Antigravity.",
        }

    return {"status": "ok"}


def antigravity_info_command(args: tuple[str, ...]) -> dict[str, Any]:
    _ = args
    return {
        "truck": "antigravity",
        "plugin_dir": PLUGIN_REL_DIR,
        "files": [PLUGIN_MANIFEST_REL, PLUGIN_HOOKS_REL, PLUGIN_SKILL_REL],
        "hook_command": HOOK_COMMAND,
        "write_tool_matcher": WRITE_TOOL_MATCHER,
        "events": ["PreToolUse", "SessionStart"],
        "auto_model_policy": "deny protected/forbidden/unverified paths; ask on modelName=auto",
    }
