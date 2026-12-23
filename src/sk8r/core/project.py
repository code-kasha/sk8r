"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/project.md
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sk8r.core.connection import CoreConnection
from sk8r.core.doctor import Doctor
from sk8r.core.git import CoreGit
from sk8r.core.messages import MessageCatalogue
from sk8r.core.paths import resolve_state_dir
from sk8r.core.records import RecordsStore
from sk8r.core.safewrite import SafeFileWriter
from sk8r.core.settings import LoadedSettings, SettingsStore
from sk8r.core.setup import SetupEngine
from sk8r.core.undo import UndoStore
from sk8r.handoff import HandoffService, get_storage_backend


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

    def handoffs(
        self,
        *,
        handoffs_path: str | None = None,
        backend: str = "markdown",
    ) -> HandoffService:
        resolved_handoffs = handoffs_path
        if resolved_handoffs is None:
            loaded = self.load_settings()
            resolved_handoffs = str(loaded.get("project", "handoffs"))
        factory = get_storage_backend(backend)
        storage = factory(
            self.project_root,
            handoffs_rel=resolved_handoffs,
            state_dir=self.state_dir,
            writer=self.writer,
            local_mode=self.local_mode,
        )
        return HandoffService(storage)

    def git(self, *, timeout_seconds: float = 15.0) -> CoreGit:
        return CoreGit.discover(self.project_root, timeout_seconds=timeout_seconds)
