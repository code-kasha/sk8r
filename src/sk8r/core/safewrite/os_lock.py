"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.2 Sol, Gemini Helium (High), GPT-6.3 Astra
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import errno
import os
import uuid
from pathlib import Path

from sk8r.core.safewrite.snapshot import read_regular_bytes

WIN_LOCK_OFFSET = 65536
_NO_HARD_LINKS = frozenset({errno.EPERM, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK})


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
    return read_regular_bytes(path, min(max_bytes, WIN_LOCK_OFFSET))


def write_whole(fd: int, content: bytes) -> None:
    if os.write(fd, content) != len(content):
        raise OSError(errno.EIO, "incomplete lockfile write")


def _write_exclusive(path: Path, content: bytes) -> None:
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
    created = os.fstat(fd)
    written = False
    try:
        write_whole(fd, content)
        os.fsync(fd)
        written = True
    finally:
        os.close(fd)
        if not written:
            _unlink_if_same(path, created)


def _unlink_if_same(path: Path, created: os.stat_result) -> None:
    try:
        if os.path.samestat(os.lstat(path), created):
            os.unlink(path)
    except OSError:
        pass


def publish_lockfile(path: Path, content: bytes) -> None:
    staged = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    _write_exclusive(staged, content)
    try:
        if os.name == "nt":
            os.rename(staged, path)
            return
        try:
            os.link(staged, path)
        except FileExistsError:
            raise
        except OSError as exc:
            if exc.errno not in _NO_HARD_LINKS:
                raise
            _write_exclusive(path, content)
    except FileExistsError:
        pass
    finally:
        try:
            os.unlink(staged)
        except OSError:
            pass
