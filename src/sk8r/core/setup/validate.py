"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/setup.md
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

from sk8r.core.errors import SetupDriftError, SetupError, Sk8rError, UnsafePathError
from sk8r.core.paths import (
    is_inside_worktree,
    is_link_or_reparse,
    resolve_project_path,
    resolve_state_dir,
    validate_relative_path,
)
from sk8r.core.safewrite.snapshot import FileSnapshot, sha256_bytes, snapshot_file
from sk8r.core.setup.models import PlannedAction, SetupContext, SetupPlan


def compute_plan_digest(
    ctx: SetupContext,
    actions: list[PlannedAction],
    *,
    allow_external_writes: bool = False,
) -> str:
    payload = {
        "project_root": str(ctx.project_root),
        "state_dir": str(ctx.state_dir),
        "mode": ctx.mode,
        "guard_choice": ctx.guard_choice,
        "tools": list(ctx.tools),
        "allow_external_writes": allow_external_writes,
        "actions": [
            {
                "step_id": a.step_id,
                "owner": a.owner,
                "kind": a.kind,
                "relative_path": a.relative_path,
                "local_state": a.local_state,
                "external_path": str(a.external_path) if a.external_path else None,
                "content_sha256": sha256_bytes(a.content) if a.content is not None else None,
                "before": (
                    {
                        "exists": a.before_snapshot.exists,
                        "size": a.before_snapshot.size,
                        "mtime_ns": a.before_snapshot.mtime_ns,
                        "dev": a.before_snapshot.dev,
                        "ino": a.before_snapshot.ino,
                        "sha256": a.before_snapshot.sha256,
                    }
                    if a.before_snapshot is not None
                    else None
                ),
            }
            for a in actions
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def resolve_action_target(ctx: SetupContext, action: PlannedAction) -> Path:
    if action.kind == "external_write":
        if action.external_path is None:
            raise SetupError(f"External setup step `{action.step_id}` must name an exact destination path.")
        ext = Path(action.external_path)
        if not ext.is_absolute():
            raise SetupError(f"External destination `{ext}` must be an absolute path.")
        if is_link_or_reparse(ext):
            raise UnsafePathError(
                f"sk8r: `{ext}` is a link, and sk8r doesn't write through links.",
                message_id="core.09a",
            )
        resolved_ext = ext.resolve(strict=False)
        if ctx.mode == "local" and is_inside_worktree(ctx.project_root, resolved_ext):
            raise UnsafePathError(
                f"sk8r: local mode leaves project files alone; external step `{action.step_id}` can't write inside the project at `{ext}`.",
                message_id="core.09d",
            )
        return ext
    if action.relative_path is None:
        raise SetupError(f"Setup step `{action.step_id}` is missing a target path.")
    if ctx.mode == "local" and not action.local_state:
        raise UnsafePathError(
            f"sk8r: local mode leaves project files alone; step `{action.step_id}` can't write `{action.relative_path}` in the project folder.",
            message_id="core.09d",
        )
    base = ctx.state_dir if action.local_state else ctx.project_root
    clean = validate_relative_path(action.relative_path, allow_git_dir=action.local_state)
    return resolve_project_path(base, clean, allow_git_dir=action.local_state, check_target_symlink=True)


def _drop_unmatched_content(ctx: SetupContext, action: PlannedAction) -> PlannedAction:
    if action.content is None or action.kind != "write_file":
        return action
    try:
        current = snapshot_file(resolve_action_target(ctx, action), include_hash=True)
    except (Sk8rError, OSError):
        return replace(action, content=None)
    matches = current.exists and current.sha256 == sha256_bytes(action.content)
    return action if matches else replace(action, content=None)


def classify_action(ctx: SetupContext, action: PlannedAction) -> tuple[PlannedAction, bool]:
    if action.already_done or action.kind == "noop":
        return _drop_unmatched_content(ctx, action), True
    target = resolve_action_target(ctx, action)
    if action.kind == "ensure_dir":
        if target.is_dir():
            return replace(action, already_done=True), True
        return replace(action, before_snapshot=FileSnapshot(exists=False)), False
    if action.kind in ("write_file", "external_write"):
        if action.content is None:
            raise SetupError(f"Setup step `{action.step_id}` has no bytes to write.")
        snap = action.before_snapshot if action.before_snapshot is not None else snapshot_file(target, include_hash=True)
        if snap.exists and snap.sha256 == sha256_bytes(action.content):
            return replace(action, before_snapshot=snap, already_done=True), True
        return replace(action, before_snapshot=snap, already_done=False), False
    raise SetupError(f"Unknown setup action kind `{action.kind}` in `{action.step_id}`.")


def validated_external_paths(plan: SetupPlan) -> tuple[Path, ...]:
    paths: list[Path] = []
    for action in plan.actions:
        if action.kind == "external_write":
            paths.append(resolve_action_target(plan.context, action))
    return tuple(paths)


def verify_plan_binding(
    project_root: Path,
    explicit_state_dir: Path | None,
    plan: SetupPlan,
) -> None:
    plan_root = Path(plan.context.project_root).resolve(strict=False)
    plan_state = Path(plan.context.state_dir).resolve(strict=False)
    expected_state = resolve_state_dir(
        project_root,
        state_dir=explicit_state_dir,
        local_mode=(plan.context.mode == "local"),
    )
    if plan_root != project_root or plan_state != expected_state:
        raise SetupError(
            f"sk8r: this setup plan belongs to `{plan_root}` (state `{plan_state}`), not `{project_root}` (state `{expected_state}`). Create a new plan for this project.",
            message_id="core.22a",
        )
    if (
        compute_plan_digest(
            plan.context,
            list(plan.actions),
            allow_external_writes=plan.allow_external_writes,
        )
        != plan.plan_digest
    ):
        raise SetupError(
            "sk8r: this setup plan no longer matches its approval digest. Create a new plan.",
            message_id="core.22a",
        )


def verify_no_drift(plan: SetupPlan) -> None:
    for action in plan.actions:
        target = resolve_action_target(plan.context, action)
        if action.kind == "ensure_dir":
            if target.exists():
                raise SetupDriftError(
                    f"sk8r: setup stopped because `{action.relative_path}` changed after you said yes. Review the updated list and confirm again.",
                    message_id="core.22a",
                )
            continue
        current = snapshot_file(target, include_hash=True)
        if action.before_snapshot is None or not current.matches_exact(action.before_snapshot):
            label = str(action.external_path or action.relative_path)
            raise SetupDriftError(
                f"sk8r: setup stopped because `{label}` changed after you said yes. Review the updated list and confirm again.",
                message_id="core.22a",
            )
