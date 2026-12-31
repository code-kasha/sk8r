"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), Claude Opus 5.6, Gemini Helium (High)
Date: 2026-12-31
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
from sk8r.core.safewrite.os_lock import (
    publish_lockfile,
    read_lock_bytes,
    try_lock_fd,
    unlock_fd,
    write_whole,
)
from sk8r.core.safewrite.snapshot import read_descriptor

__all__ = ["WorkspaceLock", "inspect_lock_file"]

_STAMP_BYTES = 1024
_MAX_RACES = 100
_UNLINK_TRIES = 50
_UNLINK_WAIT_SECONDS = 0.005


def _sharing_conflict(path: Path, exc: PermissionError) -> bool:
    code = getattr(exc, "winerror", None)
    if code is not None:
        return code in (32, 33)
    if sys.platform != "win32":
        return False
    import _winapi as win

    share_read_write = 3
    open_reparse_point = 0x00200000
    try:
        handle = win.CreateFile(
            str(path), win.GENERIC_READ | win.GENERIC_WRITE, share_read_write,
            0, win.OPEN_EXISTING, open_reparse_point, 0,
        )
    except OSError as error:
        return error.winerror in (32, 33)
    win.CloseHandle(handle)
    return False


def _padded(stamp: bytes) -> bytes:
    return stamp.ljust(_STAMP_BYTES - 1) + b"\n"


def _write_stamp(fd: int, stamp: bytes) -> None:
    content = _padded(stamp)
    os.lseek(fd, 0, os.SEEK_SET)
    write_whole(fd, content)
    os.ftruncate(fd, len(content))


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
        if isinstance(exc, PermissionError):
            return Sk8rError(
                f"sk8r: permission denied while writing to `{self.lock_file.parent}`. "
                "Nothing was written. The AI tool's sandbox may be blocking access.",
                message_id="core.09h",
            )
        return Sk8rError(f"sk8r: can't lock `{self.lock_file.parent}`: {exc}; nothing was written.", message_id="core.09g")

    def _wait(self, deadline: float) -> None:
        if time.monotonic() >= deadline:
            raise self._busy_error() from None
        time.sleep(self.poll_interval)

    def _open(self) -> int:
        flags = os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            return os.open(self.lock_file, flags)
        except FileNotFoundError:
            publish_lockfile(self.lock_file, _padded(RELEASED_STAMP))
            return os.open(self.lock_file, flags)

    def _is_current(self, fd: int) -> bool:
        if os.name == "nt":
            return True
        try:
            return os.path.samestat(os.fstat(fd), os.lstat(self.lock_file))
        except FileNotFoundError:
            return False

    def _claim(self, fd: int, state_base: Path) -> str:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise NonRegularFileError(f"sk8r: lockfile `{self.lock_file}` isn't a regular file.", message_id="core.09d")
        if not try_lock_fd(fd):
            return "busy"
        if not self._is_current(fd):
            return "replaced"
        os.lseek(fd, 0, os.SEEK_SET)
        if held_by_older_version(self.lock_file, read_descriptor(fd, MAX_LOCK_BYTES)):
            return "busy"
        assert_safe_private_path(state_base, self.lock_file, check_target=True)
        stamp = {
            "lock": OS_LOCK_MARK, "id": uuid.uuid4().hex, "pid": os.getpid(), "host": socket.gethostname(),
            "os": sys.platform, "pid_ns": current_pid_namespace(), "time_ns": time.time_ns(),
        }
        try:
            _write_stamp(fd, json.dumps(stamp, separators=(",", ":"), sort_keys=True).encode("utf-8"))
            os.fsync(fd)
        except OSError:
            self._retire(fd)
            raise
        return "held"

    def _retire(self, fd: int) -> None:
        try:
            _write_stamp(fd, RELEASED_STAMP)
        except OSError:
            pass
        try:
            if os.name != "nt" and self._is_current(fd):
                os.unlink(self.lock_file)
        except OSError:
            pass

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
                fd = self._open()
            except FileNotFoundError:
                races += 1
                if races > _MAX_RACES:
                    self._wait(deadline)
                continue
            except PermissionError as exc:
                if os.name == "nt":
                    if time.monotonic() < deadline:
                        time.sleep(self.poll_interval)
                        continue
                    if _sharing_conflict(self.lock_file, exc):
                        raise self._busy_error() from None
                raise self._cannot_lock(exc) from exc
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise SymlinkRefusedError(
                        f"sk8r: `{self.lock_file}` is a symlink, which sk8r refuses.",
                        message_id="core.09d",
                    ) from exc
                raise self._cannot_lock(exc) from exc
            outcome = "failed"
            try:
                outcome = self._claim(fd, state_base)
            except OSError as exc:
                raise self._cannot_lock(exc) from exc
            finally:
                if outcome != "held":
                    unlock_fd(fd)
                    os.close(fd)
                if outcome == "failed" and os.name == "nt":
                    self._discard_released()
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
        self._retire(fd)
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
                if read_lock_bytes(self.lock_file, MAX_LOCK_BYTES).strip() != RELEASED_STAMP:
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
