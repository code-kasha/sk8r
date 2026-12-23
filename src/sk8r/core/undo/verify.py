"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from sk8r.core.errors import UnsafePathError
from sk8r.core.paths import assert_safe_private_path, inspect_link_state
from sk8r.core.safewrite.snapshot import sha256_bytes
from sk8r.core.undo.models import UndoRecord, is_valid_sha256


def sha256_prefix(path: Path, length: int) -> str:
    digest = hashlib.sha256()
    remaining = length
    with path.open("rb") as handle:
        while remaining > 0:
            chunk = handle.read(min(65536, remaining))
            if not chunk:
                break
            digest.update(chunk)
            remaining -= len(chunk)
    return digest.hexdigest()


def read_slice(path: Path, offset: int, length: int) -> bytes:
    with path.open("rb") as handle:
        handle.seek(offset)
        return handle.read(length)


def safe_backup_path(backups_dir: Path, backup_name: str | None) -> Path | None:
    if not backup_name or any(bad in backup_name for bad in ("/", "\\", "..", "\x00")):
        return None
    try:
        assert_safe_private_path(backups_dir.parent, backups_dir, check_target=True)
        raw_candidate = backups_dir / backup_name
        assert_safe_private_path(backups_dir.parent, raw_candidate, check_target=True)
    except UnsafePathError:
        return None
    candidate = raw_candidate.resolve(strict=False)
    try:
        candidate.relative_to(backups_dir.resolve(strict=False))
    except ValueError:
        return None
    return candidate


def verify_backup(
    backup_path: Path | None,
    expected_sha256: str | None,
) -> tuple[bool, bytes | None, str | None]:
    if not is_valid_sha256(expected_sha256):
        return False, None, "its backup checksum is missing or damaged"
    if backup_path is None:
        return False, None, "its backup is missing"
    try:
        if inspect_link_state(backup_path):
            return False, None, "its backup is a link"
    except UnsafePathError:
        return False, None, "its backup can't be verified"
    if not backup_path.is_file():
        return False, None, "its backup is missing"
    try:
        data = backup_path.read_bytes()
    except OSError:
        return False, None, "its backup can't be read"
    if sha256_bytes(data) != expected_sha256:
        return False, None, "its backup is damaged"
    return True, data, None


def validate_committed_integrity(rec: UndoRecord) -> str | None:
    if not rec.committed:
        return None
    if rec.kind == "created":
        return None if is_valid_sha256(rec.after_sha256) else "missing or invalid `after_sha256` checksum"
    if rec.kind == "modified":
        if not is_valid_sha256(rec.before_sha256) or not is_valid_sha256(rec.after_sha256):
            return "missing or invalid before/after checksums"
        return None if rec.backup_name else "missing backup reference"
    if rec.kind == "appended":
        if rec.is_bounded_append:
            assert rec.append_offset is not None and rec.append_length is not None
            return (
                None
                if (rec.append_offset >= 0 and rec.append_length > 0)
                else "invalid bounded append offset or length"
            )
        if not is_valid_sha256(rec.before_sha256) or not is_valid_sha256(rec.after_sha256):
            return "missing or invalid append checksums"
        return None if rec.backup_name else "missing backup reference"
    if rec.kind == "deleted":
        if not is_valid_sha256(rec.before_sha256):
            return "missing or invalid `before_sha256` checksum"
        return None if rec.backup_name else "missing backup reference"
    if rec.kind == "dir_created":
        return None
    return f"unknown change kind `{rec.kind}`"
