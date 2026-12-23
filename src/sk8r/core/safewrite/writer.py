"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager, nullcontext
from pathlib import Path

from sk8r.core.errors import Sk8rError, UnsafePathError
from sk8r.core.paths import resolve_project_path, resolve_relative_posix, resolve_state_dir
from sk8r.core.safewrite.append import append_existing_bytes
from sk8r.core.safewrite.atomic import write_atomic_bytes
from sk8r.core.safewrite.backup import verify_backup_file
from sk8r.core.safewrite.file_ops import ensure_dir_unlocked, remove_file_unlocked
from sk8r.core.safewrite.ignore import (
    STATE_IGNORE_CONTENT,
    add_ignore_file,
    state_needs_ignore,
    sync_folder_ignore,
)
from sk8r.core.safewrite.lock import WorkspaceLock
from sk8r.core.safewrite.snapshot import FileSnapshot, WriteReceipt, snapshot_file


class SafeFileWriter:
    _verify_backup_file = staticmethod(verify_backup_file)

    def __init__(
        self,
        project_root: Path,
        *,
        state_dir: Path | None = None,
        local_mode: bool = False,
        lock_timeout_seconds: float = 0.0,
        on_commit: Callable[[WriteReceipt], object] | None = None,
        before_replace_hook: Callable[[Path], object] | None = None,
        backup_verifier: Callable[[Path, bytes, str], object] | None = None,
    ) -> None:
        self.project_root = Path(project_root).resolve(strict=False)
        self.state_dir = resolve_state_dir(self.project_root, state_dir=state_dir, local_mode=local_mode)
        self.backups_dir = self.state_dir / "backups"
        self.locks_dir = self.state_dir / "locks"
        self.unfinished_dir = self.state_dir / "unfinished"
        self.local_mode = local_mode
        self.lock_timeout_seconds = lock_timeout_seconds
        self._commit_callbacks: list[Callable[[WriteReceipt], object]] = (
            [on_commit] if on_commit is not None else []
        )
        self._preflight_callbacks: list[Callable[[], object]] = []
        self._before_replace_hook = before_replace_hook
        self._backup_verifier = backup_verifier

    def set_commit_callback(self, callback: Callable[[WriteReceipt], object] | None) -> None:
        self._commit_callbacks = [callback] if callback is not None else []

    def add_commit_callback(self, callback: Callable[[WriteReceipt], object]) -> None:
        if callback not in self._commit_callbacks:
            self._commit_callbacks.append(callback)

    def add_preflight_callback(self, callback: Callable[[], object]) -> None:
        if callback not in self._preflight_callbacks:
            self._preflight_callbacks.append(callback)

    def _run_preflight(self, *, local_state: bool) -> None:
        if not local_state:
            for callback in tuple(self._preflight_callbacks):
                callback()

    @property
    def has_commit_callback(self) -> bool:
        return bool(self._commit_callbacks)

    def _notify_commit(self, receipt: WriteReceipt) -> None:
        if not receipt.local_only:
            for callback in tuple(self._commit_callbacks):
                callback(receipt)

    @contextmanager
    def lock(self, name: str = "write") -> Generator[WorkspaceLock, None, None]:
        ws_lock = WorkspaceLock(self.locks_dir / f"{name}.lock", timeout_seconds=self.lock_timeout_seconds)
        needs_ignore = state_needs_ignore(self.project_root, self.state_dir)
        with ws_lock:
            if needs_ignore:
                add_ignore_file(self.state_dir, STATE_IGNORE_CONTENT)
            yield ws_lock

    def _resolve_target(self, relative_path: str, *, local_state: bool = False) -> tuple[Path, Path, str]:
        if local_state:
            base = self.state_dir
            target = resolve_project_path(base, relative_path, allow_git_dir=True, check_target_symlink=True)
            return base, target, resolve_relative_posix(base, target)
        if self.local_mode:
            raise UnsafePathError(
                f"sk8r: local mode leaves project files alone; refused to write `{relative_path}` in the project folder.",
                message_id="core.09d",
            )
        base = self.project_root
        target = resolve_project_path(base, relative_path, allow_git_dir=False, check_target_symlink=True)
        return base, target, resolve_relative_posix(base, target)

    def write_bytes(
        self,
        relative_path: str,
        content: bytes,
        *,
        expected_snapshot: FileSnapshot | None = None,
        create_parents: bool = True,
        local_state: bool = False,
        kind: str | None = None,
        lock_held: bool = False,
    ) -> WriteReceipt:
        with nullcontext() if lock_held else self.lock("write"):
            base, target, rel = self._resolve_target(relative_path, local_state=local_state)
            self._run_preflight(local_state=local_state)
            receipt = write_atomic_bytes(
                base, target, rel, content,
                backups_dir=self.backups_dir, unfinished_dir=self.unfinished_dir,
                expected_snapshot=expected_snapshot, create_parents=create_parents,
                local_state=local_state, kind=kind,
                before_replace_hook=self._before_replace_hook, backup_verifier=self._backup_verifier,
            )
            self._notify_commit(receipt)
            return receipt

    def write_text(
        self,
        relative_path: str,
        text: str,
        *,
        expected_snapshot: FileSnapshot | None = None,
        create_parents: bool = True,
        local_state: bool = False,
        kind: str | None = None,
        lock_held: bool = False,
    ) -> WriteReceipt:
        return self.write_bytes(
            relative_path, text.encode(),
            expected_snapshot=expected_snapshot, create_parents=create_parents,
            local_state=local_state, kind=kind, lock_held=lock_held,
        )

    def append_bytes(
        self,
        relative_path: str,
        chunk: bytes,
        *,
        create_parents: bool = True,
        local_state: bool = False,
        ensure_leading_newline: bool = False,
    ) -> WriteReceipt:
        if not chunk:
            raise Sk8rError("sk8r: nothing to append.", message_id="core.09d")
        with self.lock("write"):
            base, target, rel = self._resolve_target(relative_path, local_state=local_state)
            self._run_preflight(local_state=local_state)
            before = snapshot_file(target, include_hash=False)
            if not before.exists:
                receipt = write_atomic_bytes(
                    base, target, rel, chunk,
                    backups_dir=self.backups_dir, unfinished_dir=self.unfinished_dir,
                    expected_snapshot=before, create_parents=create_parents,
                    local_state=local_state, kind="created",
                    before_replace_hook=self._before_replace_hook, backup_verifier=self._backup_verifier,
                )
            else:
                receipt = append_existing_bytes(
                    base, target, rel, chunk, before=before, backups_dir=self.backups_dir,
                    unfinished_dir=self.unfinished_dir, local_state=local_state,
                    ensure_leading_newline=ensure_leading_newline,
                    before_replace_hook=self._before_replace_hook, backup_verifier=self._backup_verifier,
                )
            self._notify_commit(receipt)
            return receipt

    def ensure_dir(
        self,
        relative_path: str,
        *,
        local_state: bool = False,
        lock_held: bool = False,
    ) -> WriteReceipt | None:
        with nullcontext() if lock_held else self.lock("write"):
            base, target, rel = self._resolve_target(relative_path, local_state=local_state)
            self._run_preflight(local_state=local_state)
            receipt = ensure_dir_unlocked(base, target, rel, local_state=local_state)
            if receipt is not None:
                self._notify_commit(receipt)
            return receipt

    def sync_ignore_file(
        self,
        relative_dir: str,
        content: bytes,
        *,
        share: bool,
        lock_held: bool = False,
    ) -> None:
        with nullcontext() if lock_held else self.lock("write"):
            base, folder, _ = self._resolve_target(relative_dir)
            self._run_preflight(local_state=False)
            sync_folder_ignore(base, folder, content, share=share)

    def remove_file(
        self,
        relative_path: str,
        *,
        expected_snapshot: FileSnapshot | None = None,
        local_state: bool = False,
        lock_held: bool = False,
    ) -> WriteReceipt:
        with nullcontext() if lock_held else self.lock("write"):
            base, target, rel = self._resolve_target(relative_path, local_state=local_state)
            self._run_preflight(local_state=local_state)
            receipt = remove_file_unlocked(
                base, target, rel, backups_dir=self.backups_dir,
                expected_snapshot=expected_snapshot, local_state=local_state,
                before_replace_hook=self._before_replace_hook, backup_verifier=self._backup_verifier,
            )
            self._notify_commit(receipt)
            return receipt
