"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/setup.md
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from sk8r.core.errors import SettingsError
from sk8r.core.messages import MessageCatalogue
from sk8r.core.paths import resolve_project_path
from sk8r.core.safewrite.snapshot import snapshot_file
from sk8r.core.settings.toml import patch_toml_preserving_comments
from sk8r.core.settings.validate import read_toml_file
from sk8r.core.setup.models import PlannedAction, SetupContext

LOCAL_CONFIG_NAME = "sk8r.toml"


def _read_saved_setup(state_dir: Path) -> tuple[Path, dict[str, Any]] | None:
    config_path = resolve_project_path(
        state_dir, LOCAL_CONFIG_NAME, allow_git_dir=True, check_target_symlink=True
    )
    if not config_path.exists():
        return None
    data = read_toml_file(config_path, MessageCatalogue())
    if not isinstance(data.get("project", {}), dict):
        raise SettingsError(f"sk8r: `{config_path}`, `project`: should be a table.")
    return config_path, data


def has_saved_local_setup(project_root: Path, state_dir: Path) -> bool:
    if state_dir == project_root:
        return False
    saved = _read_saved_setup(state_dir)
    return saved is not None and saved[1].get("project", {}).get("mode", "local") != "project"


def plan_local_switch_off(ctx: SetupContext) -> list[PlannedAction]:
    saved = _read_saved_setup(ctx.state_dir)
    if saved is None or not has_saved_local_setup(ctx.project_root, ctx.state_dir):
        return []
    config_path, existing = saved
    before = snapshot_file(config_path, include_hash=True)
    updated = copy.deepcopy(existing)
    updated.setdefault("project", {})["mode"] = "project"
    text = config_path.read_bytes().decode("utf-8")
    return [
        PlannedAction(
            step_id="core.local_off",
            owner="core",
            description="Switch off the saved local setup, so new log, Pulse and handoff entries go to the project",
            kind="write_file",
            relative_path=LOCAL_CONFIG_NAME,
            local_state=True,
            content=patch_toml_preserving_comments(text, existing, updated, config_path).encode(),
            before_snapshot=before,
            changes=("project.mode: local -> project",),
        )
    ]
