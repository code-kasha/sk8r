"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

from pathlib import Path

from sk8r.core.errors import Sk8rError
from sk8r.core.safewrite.snapshot import read_regular_bytes, sha256_bytes


def other_line_endings(data: bytes) -> bytes | None:
    newlines, pairs = data.count(b"\n"), data.count(b"\r\n")
    if not newlines or b"\0" in data or data.count(b"\r") != pairs:
        return None
    if pairs == newlines:
        return data.replace(b"\r\n", b"\n")
    return data.replace(b"\n", b"\r\n") if not pairs else None


def matches_except_line_endings(data: bytes, expected_sha256: str | None) -> bool:
    other = other_line_endings(data)
    return other is not None and sha256_bytes(other) == expected_sha256


def file_matches(target: Path, current_sha256: str | None, expected_sha256: str | None) -> bool:
    if current_sha256 == expected_sha256:
        return True
    try:
        data = read_regular_bytes(target)
    except (OSError, Sk8rError):
        return False
    return sha256_bytes(data) == current_sha256 and matches_except_line_endings(data, expected_sha256)


def find_append(data: bytes, offset: int, length: int, sha256: str) -> tuple[bytes, int] | None:
    other = other_line_endings(data)
    if other is None or len(other) != offset + length or sha256_bytes(other[offset:]) != sha256:
        return None
    before = other[:offset]
    if len(other) < len(data):
        return before, offset + before.count(b"\n")
    return None if before.endswith(b"\r") else (before, offset - before.count(b"\n"))
