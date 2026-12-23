"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from sk8r.core.errors import (
    ConcurrentChangeError,
    NonRegularFileError,
    Sk8rError,
    SymlinkRefusedError,
)
from sk8r.core.paths import is_link_or_reparse

APPEND_TAIL_WINDOW_BYTES = 1024


def new_record_id(prefix: str = "rec") -> str:
    return f"{prefix}-{time.time_ns()}-{os.getpid()}-{uuid.uuid4().hex[:12]}"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
            total += len(chunk)
    return digest.hexdigest(), total


def read_descriptor(fd: int, limit: int | None = None) -> bytes:
    data = bytearray()
    while limit is None or len(data) < limit:
        chunk = os.read(fd, 1 << 20 if limit is None else limit - len(data))
        if not chunk:
            break
        data += chunk
    return bytes(data)


def read_regular_bytes(path: Path, limit: int | None = None) -> bytes:
    flags = os.O_RDONLY
    for name in ("O_BINARY", "O_NOFOLLOW", "O_NONBLOCK"):
        flags |= getattr(os, name, 0)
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
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "not a regular file", str(path))
        return read_descriptor(fd, limit)
    finally:
        os.close(fd)


def read_tail_digest(path: Path, size: int, *, window: int = APPEND_TAIL_WINDOW_BYTES) -> str:
    read_len = min(size, max(0, window))
    offset = max(0, size - read_len)
    with path.open("rb") as handle:
        handle.seek(offset)
        data = handle.read(read_len)
    return sha256_bytes(data)


def fsync_directory(directory: Path) -> None:
    if os.name == "nt":
        return
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def clear_readonly(path: Path) -> None:
    try:
        st = os.lstat(path)
        if not (st.st_mode & stat.S_IWRITE):
            os.chmod(path, st.st_mode | stat.S_IWRITE)
    except OSError:
        pass


@dataclass(frozen=True)
class FileSnapshot:
    exists: bool
    size: int = 0
    mtime_ns: int = 0
    dev: int = 0
    ino: int = 0
    sha256: str | None = None

    def matches_metadata(self, other: FileSnapshot) -> bool:
        if self.exists != other.exists:
            return False
        if not self.exists:
            return True
        return (
            self.size == other.size
            and self.mtime_ns == other.mtime_ns
            and self.dev == other.dev
            and self.ino == other.ino
        )

    def matches_exact(self, other: FileSnapshot) -> bool:
        if not self.matches_metadata(other):
            return False
        if not self.exists:
            return True
        if self.sha256 is not None and other.sha256 is not None:
            return self.sha256 == other.sha256
        return True


def snapshot_file(path: Path, *, include_hash: bool = True) -> FileSnapshot:
    if is_link_or_reparse(path):
        raise SymlinkRefusedError(
            f"sk8r: `{path}` is a link, and sk8r doesn't write through links. Replace it with a regular file first.",
            message_id="core.09a",
        )
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return FileSnapshot(exists=False)
    except OSError as exc:
        raise Sk8rError(f"sk8r: can't read `{path}`: {exc}.", message_id="core.09c") from exc

    if not stat.S_ISREG(st.st_mode):
        raise NonRegularFileError(
            f"sk8r: `{path}` isn't a regular file; nothing was written.",
            message_id="core.09b",
        )

    digest: str | None = None
    if include_hash:
        try:
            digest, actual_size = sha256_file(path)
        except OSError as exc:
            raise Sk8rError(f"sk8r: can't read `{path}`: {exc}.", message_id="core.09c") from exc
        if actual_size != st.st_size:
            raise ConcurrentChangeError(
                f"sk8r: `{path}` changed while sk8r was working; nothing was written. Run the command again.",
                message_id="core.09e",
            )
    return FileSnapshot(
        exists=True,
        size=st.st_size,
        mtime_ns=st.st_mtime_ns,
        dev=st.st_dev,
        ino=st.st_ino,
        sha256=digest,
    )


@dataclass(frozen=True)
class WriteReceipt:
    record_id: str
    relative_path: str
    target_path: Path
    kind: str
    before_snapshot: FileSnapshot
    after_snapshot: FileSnapshot
    backup_path: Path | None
    committed: bool
    local_only: bool = False
    append_offset: int | None = None
    append_length: int | None = None
    append_sha256: str | None = None
