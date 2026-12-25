"""
Written by: GPT-6.2 Sol, Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Gemini Helium (High), Gemini Helium (Medium)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sk8r.core.errors import ConcurrentChangeError, SetupError, Sk8rError
from sk8r.core.paths import resolve_project_path
from sk8r.core.programs import find_program
from sk8r.core.safewrite.snapshot import FileSnapshot, sha256_bytes, snapshot_file
from sk8r.core.setup.models import PlannedAction, SetupContext
from sk8r.guard import check_guard
from sk8r.trucks.codex.config import (
    HOOK_COMMAND,
    HOOKS_PATH,
    SKILL_CONTENT,
    SKILL_PATH,
    merge_hooks,
)
from sk8r.trucks.shared.promise import promise_lines

_PROMISE = promise_lines("Codex", checks_commands=False, blocks_without_hook=False)
_MAX_CONFIG_BYTES = 1024 * 1024
_SETUP_HINT = "Review a fresh `sk8r --ext codex setup plan --mode project`."


def _read_asset(root: Path, relative_path: str) -> tuple[FileSnapshot, bytes | None]:
    path = resolve_project_path(root, relative_path)
    snap = snapshot_file(path, include_hash=False)
    if not snap.exists:
        return snap, None
    with path.open("rb") as stream:
        data = stream.read(_MAX_CONFIG_BYTES + 1)
    if len(data) > _MAX_CONFIG_BYTES:
        raise SetupError(f"{relative_path} exceeds the Codex setup size limit.")
    checked = snapshot_file(path)
    if not snap.matches_metadata(checked) or sha256_bytes(data) != checked.sha256:
        raise ConcurrentChangeError(f"{relative_path} changed during inspection. Run setup again.")
    return checked, data


def _merged_hooks(existing: bytes | None) -> bytes:
    merged = merge_hooks(existing)
    if len(merged) > _MAX_CONFIG_BYTES:
        raise SetupError(f"Adding sk8r hooks would exceed the setup size limit for {HOOKS_PATH}.")
    return merged


def _is_current_skill(data: bytes | None) -> bool:
    return data is not None and data.replace(b"\r\n", b"\n") == SKILL_CONTENT


def plan_codex_setup(ctx: SetupContext) -> list[PlannedAction]:
    if ctx.mode == "local":
        return []

    hooks_snap, hooks_existing = _read_asset(ctx.project_root, HOOKS_PATH)
    skill_snap, skill_existing = _read_asset(ctx.project_root, SKILL_PATH)
    skill_current = _is_current_skill(skill_existing)
    if skill_existing is not None and not skill_current:
        raise SetupError(f"{SKILL_PATH} already exists with different content. Review it first.")

    merged_hooks = _merged_hooks(hooks_existing)

    return [
        PlannedAction(
            step_id="codex.hooks.json",
            owner="codex",
            description="Install the sk8r Codex lifecycle hooks",
            kind="write_file",
            relative_path=HOOKS_PATH,
            content=merged_hooks,
            before_snapshot=hooks_snap,
            already_done=hooks_existing == merged_hooks,
            changes=("Add sk8r hook groups and preserve existing entries", *_PROMISE),
        ),
        PlannedAction(
            step_id="codex.skill",
            owner="codex",
            description="Install the sk8r Codex workflow skill",
            kind="write_file",
            relative_path=SKILL_PATH,
            content=SKILL_CONTENT if skill_existing is None else skill_existing,
            before_snapshot=skill_snap,
            already_done=skill_current,
            changes=("Create project skill",),
        ),
    ]


def _finding(status: str, summary: str, path: str, fix_hint: str = _SETUP_HINT) -> dict[str, str]:
    return {"status": status, "group": status, "summary": summary, "path": path, "fix_hint": fix_hint}


def check_codex_setup(context: dict[str, Any]) -> dict[str, str]:
    raw_root = context.get("project_root")
    if not isinstance(raw_root, (str, Path)):
        return _finding("broken", "Codex Doctor check requires a project root.", HOOKS_PATH)
    root = Path(raw_root)

    path = HOOKS_PATH
    try:
        _, hooks = _read_asset(root, path)
        if _merged_hooks(hooks) != hooks:
            return _finding("tidy", "The sk8r Codex hook definitions are missing.", path)
        path = SKILL_PATH
        _, skill = _read_asset(root, path)
        if skill is None:
            return _finding("tidy", "The sk8r Codex workflow skill is missing.", path)
        if not _is_current_skill(skill):
            return _finding("broken", "The sk8r Codex workflow skill differs from its template.", path)
    except (Sk8rError, OSError, ValueError, RecursionError) as exc:
        return _finding("broken", f"Could not verify Codex setup: {exc}", path)

    if find_program(HOOK_COMMAND, project=root) is None:
        return _finding(
            "broken",
            f"{HOOK_COMMAND} is not on PATH outside this project.",
            HOOKS_PATH,
            f"Put the installed sk8r scripts on Codex's PATH and run `{HOOK_COMMAND} --check`.",
        )

    policy = check_guard(root)
    if not policy.allowed:
        return _finding(
            "broken",
            f"Codex write guard policy is not ready: {policy.reason}",
            policy.agreement_path or "sk8r.toml",
            policy.next_step or "Commit the project policy and agreement.",
        )
    return {"status": "ok"}
