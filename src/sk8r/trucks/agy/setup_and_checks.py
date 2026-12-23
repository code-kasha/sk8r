"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/trucks/agy.md
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from sk8r.core.errors import SymlinkRefusedError, UnsafePathError
from sk8r.core.paths import assert_no_links_within, inspect_link_state
from sk8r.core.safewrite.snapshot import snapshot_file
from sk8r.core.setup.models import PlannedAction, SetupContext
from sk8r.trucks.agy.assets import (
    HOOK_COMMAND,
    PLUGIN_HOOKS_REL,
    PLUGIN_MANIFEST_REL,
    PLUGIN_REL_DIR,
    PLUGIN_SKILL_REL,
    WRITE_TOOL_MATCHER,
    expected_plugin_files,
)

_FIX_SETUP_HINT = "Run `sk8r --ext agy setup plan` and `sk8r --ext agy setup apply`."


def plan_agy_setup(ctx: SetupContext) -> list[PlannedAction]:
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
        already_done = existing == desired_bytes
        change_note = "Up to date" if already_done else ("Update file" if snap.exists else "Create file")
        actions.append(
            PlannedAction(
                step_id=f"agy.{Path(rel_path).name}",
                owner="agy",
                description=description,
                kind="write_file",
                relative_path=rel_path,
                local_state=False,
                content=desired_bytes,
                before_snapshot=snap,
                already_done=already_done,
                changes=(change_note,),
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


def check_agy_plugin(context: dict[str, Any]) -> dict[str, Any]:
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
        if actual != desired_bytes:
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

    python_exe = shutil.which("python")
    if python_exe is None:
        return {
            "status": "broken",
            "group": "broken",
            "summary": "No `python` executable found on PATH for Antigravity hooks.json.",
            "path": PLUGIN_HOOKS_REL,
            "fix_hint": "Ensure `python` on PATH points to an environment where `sk8r` is installed.",
        }
    try:
        probe = subprocess.run(
            [python_exe, "-P", "-B", "-c", "import sk8r.trucks.agy.hook"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "status": "broken",
            "group": "broken",
            "summary": f"Failed to launch `python` for Antigravity hooks.json: {exc}",
            "path": PLUGIN_HOOKS_REL,
            "fix_hint": "Ensure `python` on PATH can launch and import `sk8r.trucks.agy.hook`.",
        }
    if probe.returncode != 0:
        return {
            "status": "broken",
            "group": "broken",
            "summary": "`python` on PATH cannot import `sk8r.trucks.agy.hook` (hooks would fail open).",
            "path": PLUGIN_HOOKS_REL,
            "fix_hint": "Install `sk8r` into the `python` environment on PATH.",
        }

    return {"status": "ok"}


def agy_info_command(args: tuple[str, ...]) -> dict[str, Any]:
    _ = args
    return {
        "truck": "agy",
        "plugin_dir": PLUGIN_REL_DIR,
        "files": [PLUGIN_MANIFEST_REL, PLUGIN_HOOKS_REL, PLUGIN_SKILL_REL],
        "hook_command": HOOK_COMMAND,
        "write_tool_matcher": WRITE_TOOL_MATCHER,
        "events": ["PreToolUse", "SessionStart"],
        "auto_model_policy": "deny protected/forbidden/unverified paths; ask on modelName=auto",
    }
