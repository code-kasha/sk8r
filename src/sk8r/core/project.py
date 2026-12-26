"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/core/project.md
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sk8r.core.connection import CoreConnection
from sk8r.core.doctor import Doctor, DoctorFinding
from sk8r.core.doctor.checks import check_settings_file
from sk8r.core.git import CoreGit
from sk8r.core.messages import MessageCatalogue
from sk8r.core.paths import resolve_state_dir
from sk8r.core.records import RecordsStore
from sk8r.core.safewrite import SafeFileWriter
from sk8r.core.settings import LoadedSettings, SettingsStore
from sk8r.core.setup import SetupEngine, has_saved_local_setup
from sk8r.core.undo import UndoStore


class Project:
    def __init__(
        self,
        project_root: Path,
        *,
        state_dir: Path | None = None,
        local_mode: bool = False,
        lock_timeout_seconds: float = 0.0,
        user_defaults_path: Path | None = None,
        user_data: dict[str, Any] | None = None,
        allow_shared_patterns: tuple[str, ...] = (),
    ) -> None:
        self.project_root = Path(project_root).resolve(strict=False)
        self.local_mode = local_mode
        self.state_dir = resolve_state_dir(
            self.project_root,
            state_dir=state_dir,
            local_mode=local_mode,
        )
        self._user_defaults_path = user_defaults_path
        self._user_data = user_data
        self.catalogue = MessageCatalogue()
        self.settings = SettingsStore(catalogue=self.catalogue)
        self.writer = SafeFileWriter(
            self.project_root,
            state_dir=self.state_dir,
            local_mode=local_mode,
            lock_timeout_seconds=lock_timeout_seconds,
        )
        self.undo = UndoStore(
            self.project_root,
            state_dir=self.state_dir,
            writer=self.writer,
        )
        self.writer.add_preflight_callback(self.undo.preflight_record)
        self.writer.add_commit_callback(self.undo.record_receipt)
        self.setup = SetupEngine(
            self.project_root,
            state_dir=self.state_dir,
            writer=self.writer,
            undo=self.undo,
            settings=self.settings,
            user_defaults_path=user_defaults_path,
            user_data=user_data,
        )
        self.connection = CoreConnection(
            catalogue=self.catalogue,
            settings=self.settings,
            setup_engine=self.setup,
        )
        self.doctor = Doctor(
            self.project_root,
            state_dir=self.state_dir,
            settings=self.settings,
            connection=self.connection,
            user_defaults_path=user_defaults_path,
            user_data=user_data,
            allow_shared_patterns=allow_shared_patterns,
            local_mode=local_mode,
        )

    @classmethod
    def open(
        cls,
        project_root: Path,
        *,
        state_dir: Path | None = None,
        local_mode: bool | None = None,
        lock_timeout_seconds: float = 0.0,
        user_defaults_path: Path | None = None,
        user_data: dict[str, Any] | None = None,
        allow_shared_patterns: tuple[str, ...] = (),
    ) -> Project:
        root = Path(project_root).resolve(strict=False)
        if local_mode is None:
            probe_state = resolve_state_dir(root, state_dir=state_dir, local_mode=False)
            resolved_local = has_saved_local_setup(root, probe_state)
        else:
            resolved_local = bool(local_mode)
        return cls(
            root,
            state_dir=state_dir,
            local_mode=resolved_local,
            lock_timeout_seconds=lock_timeout_seconds,
            user_defaults_path=user_defaults_path,
            user_data=user_data,
            allow_shared_patterns=allow_shared_patterns,
        )

    def config_path(self) -> Path | None:
        primary = (self.state_dir if self.local_mode else self.project_root) / "sk8r.toml"
        if primary.exists():
            return primary
        fallback = (self.project_root if self.local_mode else self.state_dir) / "sk8r.toml"
        return fallback if fallback.exists() else None

    def load_settings(self) -> LoadedSettings:
        cfg = self.config_path()
        return self.settings.load(
            user_defaults_path=self._user_defaults_path,
            user_data=self._user_data,
            project_config_path=cfg,
        )

    def inspect_settings(self) -> tuple[LoadedSettings | None, str, tuple[DoctorFinding, ...]]:
        loaded, mode, findings = check_settings_file(
            self.project_root,
            self.state_dir,
            self.settings,
            user_defaults_path=self._user_defaults_path,
            user_data=self._user_data,
            local_mode=self.local_mode,
        )
        return loaded, mode, tuple(findings)

    def records(
        self,
        *,
        plan_path: str | None = None,
        log_path: str | None = None,
    ) -> RecordsStore:
        resolved_plan = plan_path
        resolved_log = log_path
        if resolved_plan is None or resolved_log is None:
            loaded = self.load_settings()
            if resolved_plan is None:
                resolved_plan = str(loaded.get("project", "plan"))
            if resolved_log is None:
                resolved_log = str(loaded.get("project", "log"))
        return RecordsStore(
            self.project_root,
            plan_path=resolved_plan,
            log_path=resolved_log,
            state_dir=self.state_dir,
            writer=self.writer,
            catalogue=self.catalogue,
            local_mode=self.local_mode,
        )

    def git(self, *, timeout_seconds: float = 15.0) -> CoreGit:
        return CoreGit.discover(self.project_root, timeout_seconds=timeout_seconds)
