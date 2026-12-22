"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/records.md
"""

from __future__ import annotations

from pathlib import Path

from sk8r.core.messages import MessageCatalogue
from sk8r.core.paths import resolve_project_path, resolve_state_dir
from sk8r.core.records.append_log import append_log_action
from sk8r.core.records.models import LogEntry, PulseState
from sk8r.core.records.read_log import read_log_tail_action
from sk8r.core.records.read_pulse import read_pulse_action
from sk8r.core.records.update_pulse import update_pulse_action
from sk8r.core.safewrite import SafeFileWriter, WriteReceipt


class RecordsStore:
    def __init__(
        self,
        project_root: Path,
        *,
        plan_path: str = "TODO.md",
        log_path: str = "log.md",
        state_dir: Path | None = None,
        writer: SafeFileWriter | None = None,
        catalogue: MessageCatalogue | None = None,
        local_mode: bool = False,
    ) -> None:
        self.project_root = Path(project_root).resolve(strict=False)
        self.state_dir = resolve_state_dir(self.project_root, state_dir=state_dir, local_mode=local_mode)
        self.plan_rel = plan_path
        self.log_rel = log_path
        self.local_mode = local_mode
        self.writer = writer or SafeFileWriter(self.project_root, state_dir=self.state_dir, local_mode=local_mode)
        self.catalogue = catalogue or MessageCatalogue()
        self._notices_file = self.state_dir / "pulse_notices.json"

    def _plan_file(self) -> Path:
        base = self.state_dir if self.local_mode else self.project_root
        return resolve_project_path(base, self.plan_rel, allow_git_dir=self.local_mode, check_target_symlink=True)

    def _log_file(self) -> Path:
        base = self.state_dir if self.local_mode else self.project_root
        return resolve_project_path(base, self.log_rel, allow_git_dir=self.local_mode, check_target_symlink=True)

    def read_pulse(
        self,
        *,
        chat_id: str = "default",
        new_chat: bool = False,
        max_pulse_bytes: int = 16384,
        check_consistency: bool = True,
        max_plan_bytes: int = 262144,
    ) -> PulseState:
        return read_pulse_action(
            self._plan_file(),
            self.plan_rel,
            self._notices_file,
            self.writer,
            chat_id=chat_id,
            new_chat=new_chat,
            max_pulse_bytes=max_pulse_bytes,
            check_consistency=check_consistency,
            max_plan_bytes=max_plan_bytes,
        )

    def update_pulse(
        self,
        *,
        in_progress: tuple[str, ...] | list[str] | None = None,
        next_step: str | None = None,
        clear_next: bool = False,
    ) -> WriteReceipt:
        return update_pulse_action(
            self._plan_file(),
            self.plan_rel,
            self.writer,
            local_mode=self.local_mode,
            in_progress=in_progress,
            next_step=next_step,
            clear_next=clear_next,
        )

    def append_log(
        self,
        message: str | None = None,
        *,
        message_id: str | None = None,
        message_kwargs: dict[str, object] | None = None,
        actor: str = "sk8r",
    ) -> tuple[LogEntry, WriteReceipt]:
        return append_log_action(
            self.log_rel,
            self.writer,
            self.catalogue,
            local_mode=self.local_mode,
            message=message,
            message_id=message_id,
            message_kwargs=message_kwargs,
            actor=actor,
        )

    def read_log_tail(self, *, limit: int = 20, max_bytes: int = 65536) -> tuple[LogEntry, ...]:
        return read_log_tail_action(self._log_file(), limit=limit, max_bytes=max_bytes)
