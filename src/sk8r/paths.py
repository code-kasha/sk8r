"""Repository-relative path validation.

Settings name paths relative to the repository root, written with forward slashes
on every platform. Validation happens in two stages: a pure syntactic check that
needs no filesystem, and a resolution check that follows links on disk and
refuses anything that ends up outside the repository.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

_DRIVE = re.compile(r"^[A-Za-z]:")


class PathError(ValueError):
    """A configured path is not a safe repository-relative path."""


def validate_relative(raw: str) -> PurePosixPath:
    """Check a configured path's syntax and return it normalized.

    Accepts forward-slash paths such as ``backend``, ``./frontend/package.json``
    or ``.``. Rejects empty strings, absolute paths, Windows drive or network
    paths, backslashes and ``..`` components.
    """
    if not raw.strip():
        raise PathError("must not be empty")
    if "\0" in raw:
        raise PathError("must not contain a NUL character")
    if "\\" in raw:
        raise PathError("use forward slashes (/), not backslashes")
    if raw.startswith("/"):
        raise PathError("must be relative to the repository, not absolute")
    if _DRIVE.match(raw):
        raise PathError("must be relative to the repository, not a drive path")
    parts = [part for part in raw.split("/") if part not in ("", ".")]
    if ".." in parts:
        raise PathError("must not contain '..'")
    return PurePosixPath(*parts) if parts else PurePosixPath(".")


def resolve_inside(root: Path, relative: PurePosixPath) -> Path:
    """Resolve a validated relative path under ``root``, following links.

    The path does not need to exist. Raises :class:`PathError` when the resolved
    location is outside the resolved repository root, for example through a
    symbolic link that points elsewhere.
    """
    resolved_root = root.resolve()
    target = resolved_root.joinpath(*relative.parts).resolve()
    if target != resolved_root and not target.is_relative_to(resolved_root):
        raise PathError("points outside the repository (through a link)")
    return target
