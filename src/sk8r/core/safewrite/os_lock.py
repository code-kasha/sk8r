"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.2 Sol, Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import errno
import os
from pathlib import Path

from sk8r.core.errors import SymlinkRefusedError

WIN_LOCK_OFFSET = 65536


def try_lock_fd(fd: int) -> bool:
    if os.name == "nt":
        import msvcrt

        try:
            os.lseek(fd, WIN_LOCK_OFFSET, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except PermissionError:
            return False
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLOCK):
                return False
            raise

    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
            return False
        raise


def unlock_fd(fd: int) -> None:
    if os.name == "nt":
        import msvcrt

        try:
            os.lseek(fd, WIN_LOCK_OFFSET, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        return

    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


def read_lock_bytes(path: Path, max_bytes: int) -> bytes:
    limit = min(max_bytes, WIN_LOCK_OFFSET)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise SymlinkRefusedError(
                f"sk8r: `{path}` is a symlink, which sk8r refuses.",
                message_id="core.09d",
            ) from exc
        raise
    try:
        return os.read(fd, limit)
    finally:
        os.close(fd)
