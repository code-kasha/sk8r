"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), Claude Opus 5.6, Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import errno
import json
import os
import socket
import stat
import sys
import time
import uuid
from pathlib import Path
from typing import Self

from sk8r.core.errors import (
    LockBusyError,
    NonRegularFileError,
    Sk8rError,
    SymlinkRefusedError,
)
from sk8r.core.paths import assert_safe_private_path, ensure_private_dir
from sk8r.core.safewrite.lock_info import (
    MAX_LOCK_BYTES,
    OS_LOCK_MARK,
    RELEASED_STAMP,
    current_pid_namespace,
    held_by_older_version,
    inspect_lock_file,
)
from sk8r.core.safewrite.os_lock import read_lock_bytes, try_lock_fd, unlock_fd

__all__ = ["WorkspaceLock", "inspect_lock_file"]

_SETTLE_POLLS = 5
_SETTLE_SECONDS = 0.01
_MAX_RACES = 100
_UNLINK_TRIES = 10
_UNLINK_WAIT_SECONDS = 0.005


def _read_start(fd: int) -> bytes:
    os.lseek(fd, 0, os.SEEK_SET)
    return os.read(fd, MAX_LOCK_BYTES)


def _replace_content(fd: int, content: bytes) -> None:
    os.lseek(fd, 0, os.SEEK_SET)
    os.ftruncate(fd, 0)
    os.write(fd, content)


class WorkspaceLock:
    def __init__(self, lock_file: Path, *, timeout_seconds: float = 0.0, poll_interval: float = 0.01) -> None:
        self.lock_file = Path(lock_file)
        self.timeout_seconds = timeout_seconds
        self.poll_interval = poll_interval
        self._fd: int | None = None

    def _busy_error(self) -> LockBusyError:
        diag = inspect_lock_file(self.lock_file)
        if diag.get("state") in ("idle", "absent"):
            diag = {**diag, "state": "acquiring", "guidance": "Another sk8r command is acquiring the lock; wait for it to finish."}
        guidance = diag.get("guidance", "Run this again when it has finished.")
        return LockBusyError(
            f"sk8r: another sk8r command is working in `{self.lock_file.parent}` ({diag.get('state', 'busy')}); nothing was written. {guidance}",
            message_id="core.09f", details=diag,
        )

    def _cannot_lock(self, exc: Exception) -> Sk8rError:
        return Sk8rError(f"sk8r: can't lock `{self.lock_file.parent}`: {exc}; nothing was written.", message_id="core.09g")

    def _wait(self, deadline: float) -> None:
        if time.monotonic() >= deadline:
            raise self._busy_error() from None
        time.sleep(self.poll_interval)

    def _open(self) -> tuple[int, bool]:
        flags = os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            return os.open(self.lock_file, flags | os.O_CREAT | os.O_EXCL, 0o600), True
        except FileExistsError:
            return os.open(self.lock_file, flags), False

    def _is_current(self, fd: int) -> bool:
        if os.name == "nt":
            return True
        try:
            return os.path.samestat(os.fstat(fd), os.lstat(self.lock_file))
        except FileNotFoundError:
            return False

    def _older_version_holds(self, fd: int) -> bool:
        raw = _read_start(fd)
        for _ in range(_SETTLE_POLLS):
            if raw:
                break
            time.sleep(_SETTLE_SECONDS)
            raw = _read_start(fd)
        return held_by_older_version(self.lock_file, raw)

    def _claim(self, fd: int, *, created: bool, state_base: Path) -> str:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise NonRegularFileError(f"sk8r: lockfile `{self.lock_file}` isn't a regular file.", message_id="core.09d")
        if not try_lock_fd(fd):
            return "busy"
        if not created and self._older_version_holds(fd):
            return "busy"
        if not self._is_current(fd):
            return "replaced"
        assert_safe_private_path(state_base, self.lock_file, check_target=True)
        stamp = {
            "lock": OS_LOCK_MARK, "id": uuid.uuid4().hex, "pid": os.getpid(), "host": socket.gethostname(),
            "os": sys.platform, "pid_ns": current_pid_namespace(), "time_ns": time.time_ns(),
        }
        _replace_content(fd, (json.dumps(stamp, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8"))
        os.fsync(fd)
        return "held"

    def acquire(self) -> None:
        if self._fd is not None:
            raise Sk8rError(f"sk8r: lock `{self.lock_file}` is already held by this instance.", message_id="core.09g")
        parent = self.lock_file.parent
        state_base = parent.parent if parent.name == "locks" else parent
        try:
            ensure_private_dir(state_base, parent)
        except (OSError, NonRegularFileError) as exc:
            raise self._cannot_lock(exc) from exc

        deadline = time.monotonic() + max(0.0, self.timeout_seconds)
        races = 0
        while True:
            assert_safe_private_path(state_base, self.lock_file, check_target=True)
            try:
                fd, created = self._open()
            except FileNotFoundError:
                races += 1
                if races > _MAX_RACES:
                    self._wait(deadline)
                continue
            except PermissionError as exc:
                if os.name != "nt":
                    raise self._cannot_lock(exc) from exc
                self._wait(deadline)
                continue
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise SymlinkRefusedError(
                        f"sk8r: `{self.lock_file}` is a symlink, which sk8r refuses.",
                        message_id="core.09d",
                    ) from exc
                raise self._cannot_lock(exc) from exc
            outcome = "failed"
            try:
                outcome = self._claim(fd, created=created, state_base=state_base)
            except OSError as exc:
                raise self._cannot_lock(exc) from exc
            finally:
                if outcome != "held":
                    unlock_fd(fd)
                    os.close(fd)
            if outcome == "held":
                self._fd = fd
                return
            if outcome == "replaced":
                races += 1
                if races <= _MAX_RACES:
                    continue
            self._wait(deadline)

    def release(self) -> None:
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            _replace_content(fd, RELEASED_STAMP)
            if os.name != "nt" and self._is_current(fd):
                os.unlink(self.lock_file)
        except OSError:
            pass
        finally:
            unlock_fd(fd)
            try:
                os.close(fd)
            except OSError:
                pass
        if os.name == "nt":
            self._discard_released()

    def _discard_released(self) -> None:
        for _ in range(_UNLINK_TRIES):
            try:
                if read_lock_bytes(self.lock_file, MAX_LOCK_BYTES) != RELEASED_STAMP:
                    return
                os.unlink(self.lock_file)
                return
            except FileNotFoundError:
                return
            except (OSError, SymlinkRefusedError):
                time.sleep(_UNLINK_WAIT_SECONDS)

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.release()
