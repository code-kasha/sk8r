"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Gemini Helium (High), Gemini Helium (Medium), Claude Sonnet 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/claude.md
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from sk8r.core.errors import ConcurrentChangeError, Sk8rError
from sk8r.core.paths import resolve_project_path
from sk8r.core.programs import find_program
from sk8r.core.safewrite.snapshot import FileSnapshot, sha256_bytes, snapshot_file
from sk8r.core.setup.models import PlannedAction, SetupContext
from sk8r.guard import check_guard
from sk8r.trucks.claude.config import (
    HOOK_COMMAND,
    LOCAL_SETTINGS_PATH,
    SETTINGS_PATH,
    SKILL_CONTENT,
    SKILL_PATH,
    guard_state,
    merge_settings,
    parse_settings,
)
from sk8r.trucks.shared.promise import promise_lines

_PROMISE = promise_lines("Claude Code", checks_commands=True, blocks_without_hook=True)
_SETUP_HINT = "Review `sk8r --ext claude setup plan --mode project`, then apply it."


def _read_file(root: Path, relative_path: str) -> tuple[FileSnapshot, bytes | None]:
    path = resolve_project_path(root, relative_path)
    snapshot = snapshot_file(path)
    if not snapshot.exists:
        return snapshot, None
    data = path.read_bytes()
    if sha256_bytes(data) != snapshot.sha256:
        raise ConcurrentChangeError(f"{relative_path} changed while it was being read. Run setup again.")
    return snapshot, data


def _is_current_skill(data: bytes | None) -> bool:
    return data is not None and data.replace(b"\r\n", b"\n") == SKILL_CONTENT


def plan_claude_setup(ctx: SetupContext) -> list[PlannedAction]:
    if ctx.mode == "local":
        return []
    settings_snapshot, settings = _read_file(ctx.project_root, SETTINGS_PATH)
    skill_snapshot, skill = _read_file(ctx.project_root, SKILL_PATH)
    files = (
        (
            SETTINGS_PATH,
            "Add the sk8r hooks to Claude Code project settings",
            settings_snapshot,
            settings,
            merge_settings(settings),
            "Add or refresh the sk8r hooks; keep every other setting",
        ),
        (
            SKILL_PATH,
            "Write the sk8r workflow skill for Claude Code",
            skill_snapshot,
            skill,
            skill if _is_current_skill(skill) else SKILL_CONTENT,
            "Replace the existing file",
        ),
    )
    return [
        PlannedAction(
            step_id=f"claude.{Path(path).name}",
            owner="claude",
            description=description,
            kind="write_file",
            relative_path=path,
            content=desired,
            before_snapshot=snapshot,
            already_done=existing == desired,
            changes=(
                ("Create file" if existing is None else update_note,)
                + (_PROMISE if path == SETTINGS_PATH else ())
            ),
        )
        for path, description, snapshot, existing, desired, update_note in files
    ]


def _finding(status: str, summary: str, path: str, fix_hint: str = _SETUP_HINT) -> dict[str, str]:
    return {"status": status, "group": status, "summary": summary, "path": path, "fix_hint": fix_hint}


def _check_disabled(root: Path, settings: bytes) -> dict[str, str] | None:
    path = SETTINGS_PATH
    disabled = parse_settings(settings).get("disableAllHooks")
    try:
        _, local = _read_file(root, LOCAL_SETTINGS_PATH)
        local_settings = parse_settings(local, LOCAL_SETTINGS_PATH) if local is not None else {}
    except (Sk8rError, OSError) as exc:
        return _finding(
            "broken",
            f"Could not check the local Claude Code settings: {exc}",
            LOCAL_SETTINGS_PATH,
            "Fix this file, then run Doctor again.",
        )
    if (choice := local_settings.get("disableAllHooks")) is not None:
        path, disabled = LOCAL_SETTINGS_PATH, choice
    if not disabled:
        return None
    return _finding(
        "broken",
        "`disableAllHooks` is on, so Claude Code does not run the sk8r guard.",
        path,
        "Remove `disableAllHooks` or set it to false.",
    )


def _check_hook_command(root: Path) -> dict[str, str] | None:
    hint = f"Install sk8r so `{HOOK_COMMAND} --check` works in the shell that starts Claude Code."
    executable = find_program(HOOK_COMMAND, project=root)
    if executable is None:
        return _finding(
            "broken", f"`{HOOK_COMMAND}` is not on PATH outside this project, and Claude Code needs it to check edits.", SETTINGS_PATH, hint
        )
    try:
        probe = subprocess.run([executable, "--check"], capture_output=True, timeout=5, check=False)
        failure = "" if probe.returncode == 0 else f"exit code {probe.returncode}"
    except (OSError, subprocess.TimeoutExpired) as exc:
        failure = str(exc)
    if failure:
        return _finding("broken", f"`{HOOK_COMMAND} --check` failed: {failure}", SETTINGS_PATH, hint)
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


def check_claude_setup(context: dict[str, Any]) -> dict[str, str]:
    raw_root = context.get("project_root")
    if not isinstance(raw_root, (str, Path)):
        return _finding("broken", "Doctor did not supply a project root.", SETTINGS_PATH)
    root = Path(raw_root)
    try:
        _, settings = _read_file(root, SETTINGS_PATH)
        state = guard_state(settings)
        if settings is None or state == "missing":
            return _finding("tidy", "The sk8r hooks for Claude Code are not installed.", SETTINGS_PATH)
        problem = _check_disabled(root, settings)
        if problem is None and state == "weakened":
            problem = _finding(
                "broken", "The sk8r guard for Claude Code was changed or removed.", SETTINGS_PATH
            )
        problem = problem or _check_hook_command(root) or _check_policy(root)
        if problem is not None:
            return problem
        if state == "outdated":
            return _finding("tidy", "The sk8r hooks for Claude Code are from an older version.", SETTINGS_PATH)
        if merge_settings(settings) != settings:
            return _finding("tidy", "The sk8r hooks for Claude Code are out of date.", SETTINGS_PATH)
        _, skill = _read_file(root, SKILL_PATH)
        if not _is_current_skill(skill):
            return _finding("tidy", "The sk8r skill for Claude Code is missing or out of date.", SKILL_PATH)
    except (Sk8rError, OSError) as exc:
        return _finding(
            "broken",
            f"Could not check the Claude Code setup: {exc}",
            SETTINGS_PATH,
            "Fix the file named in this message, then run Doctor again.",
        )
    return {"status": "ok"}
