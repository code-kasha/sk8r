"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path
from typing import Self

from sk8r.core.errors import LockBusyError, Sk8rError


class WorkspaceLock:
    def __init__(
        self,
        lock_file: Path,
        *,
        timeout_seconds: float = 0.0,
        poll_interval: float = 0.01,
    ) -> None:
        self.lock_file = Path(lock_file)
        self.timeout_seconds = timeout_seconds
        self.poll_interval = poll_interval
        self._fd: int | None = None

    def acquire(self) -> None:
        self.lock_file.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + max(0.0, self.timeout_seconds)
        payload = f"pid={os.getpid()} time_ns={time.time_ns()} id={uuid.uuid4().hex}\n".encode()
        while True:
            try:
                fd = os.open(self.lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise LockBusyError(
                        f"sk8r: another sk8r command is working in `{self.lock_file.parent}`; nothing was written. Run this again when it has finished.",
                        message_id="core.09f",
                    ) from None
                time.sleep(self.poll_interval)
                continue
            except PermissionError as exc:
                if os.name == "nt":
                    if time.monotonic() >= deadline:
                        raise LockBusyError(
                            f"sk8r: another sk8r command is working in `{self.lock_file.parent}`; nothing was written. Run this again when it has finished.",
                            message_id="core.09f",
                        ) from None
                    time.sleep(self.poll_interval)
                    continue
                raise Sk8rError(
                    f"sk8r: can't lock `{self.lock_file.parent}`: {exc}; nothing was written.",
                    message_id="core.09g",
                ) from exc
            except OSError as exc:
                raise Sk8rError(
                    f"sk8r: can't lock `{self.lock_file.parent}`: {exc}; nothing was written.",
                    message_id="core.09g",
                ) from exc
            try:
                os.write(fd, payload)
                os.fsync(fd)
            except OSError:
                os.close(fd)
                self._unlink_quietly()
                raise
            self._fd = fd
            return

    def release(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            finally:
                self._fd = None
            self._unlink_quietly()

    def _unlink_quietly(self) -> None:
        try:
            self.lock_file.unlink()
        except OSError:
            pass

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.release()
