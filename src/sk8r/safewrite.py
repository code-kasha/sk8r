"""Replace one file safely: no links, a temporary file beside it, then ``os.replace``.

Shared by ``sk8r init`` and ``sk8r pack``. The caller reads with
:func:`read_regular`, works out the new bytes in memory, and hands both to
:func:`replace_file`, which refuses when the file changed in between.
"""

from __future__ import annotations

import os
import platform
import secrets
import stat
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from functools import partial
from pathlib import Path

LOCK = ".sk8r.lock"  # only on Windows and in WSL, and only while a command holds the lock
_REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT: Windows links and junctions


class SafeWriteError(Exception):
    """The file cannot be read or replaced safely; nothing was written."""


def read_regular(target: Path) -> bytes | None:
    """Return the current file's bytes, or ``None`` when there is no file.

    Links are refused rather than followed: writing would replace the link or
    change a file somewhere else.
    """
    try:
        status = os.lstat(target)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise SafeWriteError(f"{target} cannot be inspected: {exc}") from exc
    if stat.S_ISLNK(status.st_mode) or getattr(status, "st_file_attributes", 0) & _REPARSE_POINT:
        raise SafeWriteError(
            f"{target} is a link; sk8r does not write through links. Replace it with a regular file first."
        )
    if not stat.S_ISREG(status.st_mode):
        raise SafeWriteError(f"{target} is not a regular file; nothing written.")
    try:
        return target.read_bytes()
    except OSError as exc:
        raise SafeWriteError(f"{target} cannot be read: {exc}") from exc


def replace_file(target: Path, old_bytes: bytes | None, new_bytes: bytes) -> None:
    """Replace ``target`` atomically, provided it still holds ``old_bytes``.

    ``old_bytes`` is ``None`` when the file is being created. On any failure the
    original is left as it was and the temporary file is removed.
    """
    temporary = target.with_name(f".{target.name}.{secrets.token_hex(8)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(temporary, flags, 0o666)
    except OSError as exc:
        raise SafeWriteError(f"cannot write in {target.parent}: {exc}") from exc
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(new_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        # The file may have changed, or become a link, since it was read.
        if read_regular(target) != old_bytes:
            raise SafeWriteError(f"{target} changed while sk8r was working; nothing written. Run the command again.")
        if old_bytes is not None and os.name != "nt":
            os.chmod(temporary, stat.S_IMODE(os.lstat(target).st_mode))
        os.replace(temporary, target)
    except BaseException as exc:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        if isinstance(exc, OSError):
            raise SafeWriteError(f"{target} could not be written: {exc}") from exc
        raise


_WSL = sys.platform == "linux" and "microsoft" in platform.release().casefold()


def _try_lock(root: Path) -> Callable[[], None] | None:
    """Take the project's lock and return how to give it back, or ``None`` while another command has it."""
    if sys.platform == "win32":
        try:
            # Windows deletes the file when the descriptor is closed, also when the program is killed.
            descriptor = os.open(root / LOCK, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_TEMPORARY)
        except (FileExistsError, PermissionError):  # the second while Windows is still deleting it
            return None
        return partial(os.close, descriptor)
    import fcntl

    descriptor = os.open(root, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if _WSL and not _stop_windows(root / LOCK):
            os.close(descriptor)
            return None
    except BlockingIOError:
        os.close(descriptor)
        return None
    except BaseException:
        os.close(descriptor)
        raise

    def release() -> None:
        if _WSL:
            with suppress(OSError):
                (root / LOCK).rmdir()
        os.close(descriptor)

    return release


def _stop_windows(path: Path) -> bool:
    """In WSL, take the name that Windows programs look for, because the two systems don't see each other's locks.

    It is an empty folder: made in one step, and never mistaken for the file that a Windows program makes. The caller
    has the lock among WSL programs, so a folder that is already there is from one that was killed.
    """
    try:
        path.mkdir()
    except FileExistsError:
        return path.is_dir() and not path.is_symlink()
    except PermissionError:  # Windows is still deleting its file
        return False
    return True


@contextmanager
def locked(root: Path, wait: float = 30) -> Iterator[None]:
    """Let only one sk8r command at a time read, decide and write in ``root``, also one in Windows and one in WSL.

    The lock is on the project folder and not in ``.git``, where a model in a sandbox may not write. A program
    that ends in any way gives it back. Only one that is killed in WSL can leave its folder, which stops Windows until the next command in WSL.
    """
    end = time.monotonic() + wait
    try:
        while (release := _try_lock(root)) is None:
            if time.monotonic() > end:
                raise SafeWriteError(
                    f"another sk8r command is still working in {root}, or {LOCK} cannot be created there; "
                    "nothing written. Run the command again."
                )
            time.sleep(0.05)
    except OSError as exc:
        raise SafeWriteError(f"{root} cannot be locked: {exc}; nothing written.") from exc
    try:
        yield
    finally:
        release()
