"""Repository-relative path patterns for the agents kit (DESIGN, "Phase 4: agents kit").

A pattern is a forward-slash path whose segments may hold ``fnmatch`` wildcards: ``*`` and
``?`` match within one folder name, ``[...]`` a set of characters, and a segment that is
exactly ``**`` matches any number of folders, none included. Matching is case-sensitive
on every platform, so the same records give the same answer on Linux, macOS and Windows.
Python 3.11 has no ``PurePath.full_match``, so the matcher is written out here.
"""

from __future__ import annotations

import re
from fnmatch import fnmatchcase

_DRIVE = re.compile(r"^[A-Za-z]:")


class PatternError(ValueError):
    """A configured pattern is not a safe repository-relative pattern."""


def validate_pattern(raw: str) -> str:
    """Check a pattern's syntax and return it without ``./`` segments.

    Rejects empty patterns, backslashes, absolute or drive paths, ``..``, empty segments
    and ``**`` mixed with other characters in one segment (write ``**/*.pem``, not ``**.pem``).
    """
    if not raw.strip():
        raise PatternError("must not be empty")
    if "\0" in raw:
        raise PatternError("must not contain a NUL character")
    if "\\" in raw:
        raise PatternError("use forward slashes (/), not backslashes")
    if raw.startswith("/"):
        raise PatternError("must be relative to the repository, not absolute")
    if _DRIVE.match(raw):
        raise PatternError("must be relative to the repository, not a drive path")
    parts = [part for part in raw.split("/") if part != "."]
    if not parts:
        raise PatternError("must name something inside the repository")
    if any(part == "" for part in parts):
        raise PatternError("must not contain empty segments ('//' or a trailing '/')")
    if ".." in parts:
        raise PatternError("must not contain '..'")
    if any("**" in part and part != "**" for part in parts):
        raise PatternError("'**' must be a whole segment, such as 'src/**' or '**/*.pem'")
    return "/".join(parts)


def matches(pattern: str, path: str) -> bool:
    """Whether the repository-relative ``path`` matches the validated ``pattern``.

    ``path`` may use backslashes (Windows-style input); they are read as separators.
    """
    segments = [part for part in path.replace("\\", "/").split("/") if part not in ("", ".")]
    return _match(pattern.split("/"), segments)


def matches_any(patterns: tuple[str, ...] | list[str], path: str) -> bool:
    """Whether ``path`` matches at least one of ``patterns``."""
    return any(matches(pattern, path) for pattern in patterns)


def _match(pattern: list[str], path: list[str]) -> bool:
    # Iterative backtracking over the last '**' seen, as for '*' in a string.
    p = s = 0
    star: tuple[int, int] | None = None
    while s < len(path):
        if p < len(pattern) and pattern[p] == "**":
            star = (p, s)
            p += 1
        elif p < len(pattern) and fnmatchcase(path[s], pattern[p]):
            p += 1
            s += 1
        elif star is not None:
            p = star[0] + 1
            s = star[1] + 1
            star = (star[0], s)
        else:
            return False
    while p < len(pattern) and pattern[p] == "**":
        p += 1
    return p == len(pattern)
