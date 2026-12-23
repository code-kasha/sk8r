"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/setup.md
"""

from __future__ import annotations

import copy
import tomllib
from dataclasses import replace
from pathlib import Path
from typing import Any

from sk8r.core.errors import SettingsError
from sk8r.core.paths import resolve_project_path
from sk8r.core.safewrite.snapshot import FileSnapshot, sha256_bytes, snapshot_file
from sk8r.core.settings import SUPPORTED_SCHEMA_VERSION, SettingsStore
from sk8r.core.settings.toml import (
    diff_config_dicts,
    dump_toml,
    patch_toml_preserving_comments,
)
from sk8r.core.setup.local import plan_local_switch_off
from sk8r.core.setup.models import PlannedAction, SetupContext


def render_initial_plan(project_name: str) -> bytes:
    return (
        f"# {project_name}\n\n"
        "## Pulse\n\n"
        "- In progress:\n"
        "  - nothing in progress\n"
        "- Next: define the first task\n\n"
        "## Tasks\n\n"
    ).encode()


def plan_core_setup_actions(
    settings: SettingsStore,
    ctx: SetupContext,
    *,
    user_defaults_path: Path | None = None,
    user_data: dict[str, Any] | None = None,
) -> list[PlannedAction]:
    local_config = ctx.mode == "local"
    config_base = ctx.state_dir if local_config else ctx.project_root
    config_path = resolve_project_path(
        config_base,
        "sk8r.toml",
        allow_git_dir=local_config,
        check_target_symlink=True,
    )

    existing_data: dict[str, Any] = {}
    existing_raw_text = ""
    existing_raw_bytes = b""
    config_existed = config_path.exists()
    config_before: FileSnapshot
    if config_existed:
        try:
            meta_before = snapshot_file(config_path, include_hash=False)
            existing_raw_bytes = config_path.read_bytes()
            config_before = replace(meta_before, sha256=sha256_bytes(existing_raw_bytes))
            existing_raw_text = existing_raw_bytes.decode("utf-8")
            parsed_existing = tomllib.loads(existing_raw_text)
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise SettingsError(f"sk8r: can't read existing `{config_path}`: {exc}.") from exc
        if not isinstance(parsed_existing, dict):
            raise SettingsError(f"sk8r: `{config_path}` should be a TOML table.")
        existing_data = parsed_existing
    else:
        config_before = FileSnapshot(exists=False)

    merged = copy.deepcopy(existing_data)
    merged.setdefault("schema_version", SUPPORTED_SCHEMA_VERSION)
    for sec in ("project", "safety"):
        if merged.get(sec) is not None and not isinstance(merged[sec], dict):
            raise SettingsError(f"sk8r: `{config_path}`, `{sec}`: should be a table.")

    project_tbl: dict[str, Any] = (
        dict(merged["project"]) if isinstance(merged.get("project"), dict) else {}
    )
    project_tbl["name"] = (
        ctx.project_name if ctx.project_name is not None else project_tbl.get("name", "project")
    )
    project_tbl["kind"] = (
        ctx.project_kind if ctx.project_kind is not None else project_tbl.get("kind", "code")
    )
    project_tbl["mode"] = ctx.mode
    merged["project"] = project_tbl

    safety_tbl: dict[str, Any] = (
        dict(merged["safety"]) if isinstance(merged.get("safety"), dict) else {}
    )
    safety_tbl["guard_level"] = ctx.guard_choice
    merged["safety"] = safety_tbl

    loaded = settings.load(
        user_defaults_path=user_defaults_path,
        user_data=user_data,
        project_data=merged,
    )

    diffs = tuple(diff_config_dicts(existing_data, merged)) if config_existed else ()
    config_already_done = config_existed and not diffs
    if config_existed:
        rendered_bytes = (
            existing_raw_bytes
            if config_already_done
            else patch_toml_preserving_comments(
                existing_raw_text,
                existing_data,
                merged,
                config_path,
            ).encode()
        )
        cfg_desc = (
            "Keep existing `sk8r.toml` (already matches)"
            if config_already_done
            else "Update `sk8r.toml`: " + "; ".join(diffs)
        )
    else:
        rendered_bytes = dump_toml(merged).encode()
        cfg_desc = (
            "Write local `sk8r.toml` without touching project files"
            if local_config
            else "Create `sk8r.toml` with your project settings and guard choice"
        )

    actions = [
        PlannedAction(
            step_id="core.config",
            owner="core",
            description=cfg_desc,
            kind="write_file",
            relative_path="sk8r.toml",
            local_state=local_config,
            content=rendered_bytes,
            before_snapshot=config_before,
            already_done=config_already_done,
            changes=diffs,
        )
    ]
    if local_config:
        return actions

    plan_rel = str(loaded.get("project", "plan"))
    log_rel = str(loaded.get("project", "log"))
    plan_target = resolve_project_path(
        ctx.project_root, plan_rel, allow_git_dir=False, check_target_symlink=True
    )
    log_target = resolve_project_path(
        ctx.project_root, log_rel, allow_git_dir=False, check_target_symlink=True
    )
    actions.append(
        PlannedAction(
            step_id="core.plan",
            owner="core",
            description=f"Create `{plan_rel}` with the Pulse at the top",
            kind="write_file",
            relative_path=plan_rel,
            content=render_initial_plan(str(project_tbl["name"])),
            already_done=plan_target.exists(),
        )
    )
    actions.append(
        PlannedAction(
            step_id="core.log",
            owner="core",
            description=f"Create append-only `{log_rel}`",
            kind="write_file",
            relative_path=log_rel,
            content=b"# Log\n\n",
            already_done=log_target.exists(),
        )
    )
    actions.extend(plan_local_switch_off(ctx))
    return actions
