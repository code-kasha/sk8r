"""Replace one file safely: no links, a temporary file beside it, then ``os.replace``.

Shared by ``sk8r init`` and ``sk8r pack``. The caller reads with
:func:`read_regular`, works out the new bytes in memory, and hands both to
:func:`replace_file`, which refuses when the file changed in between.
"""

from __future__ import annotations

import os
import secrets
import stat
from pathlib import Path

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
