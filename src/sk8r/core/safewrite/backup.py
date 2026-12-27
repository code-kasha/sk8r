"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-27
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from pathlib import Path

from sk8r.core.errors import (
    BackupError,
    BackupVerificationError,
    ConcurrentChangeError,
    NonRegularFileError,
)
from sk8r.core.paths import assert_safe_private_path, ensure_private_dir
from sk8r.core.safewrite.snapshot import FileSnapshot, fsync_directory, sha256_bytes


def verify_backup_file(backup_path: Path, expected_bytes: bytes, expected_digest: str) -> None:
    try:
        verified_bytes = backup_path.read_bytes()
    except OSError as exc:
        raise BackupVerificationError(
            f"sk8r: backup verification failed for `{backup_path}`: {exc}.",
            message_id="core.09c",
        ) from exc
    if len(verified_bytes) != len(expected_bytes) or sha256_bytes(verified_bytes) != expected_digest:
        raise BackupVerificationError(
            f"sk8r: backup verification failed for `{backup_path}`; original file was left untouched.",
            message_id="core.09d",
        )


def write_verified_backup(
    backups_dir: Path,
    record_id: str,
    suffix: str,
    payload: bytes,
    expected_digest: str,
    verifier: Callable[[Path, bytes, str], object] | None = None,
) -> Path:
    state_dir = backups_dir.parent
    try:
        ensure_private_dir(state_dir, backups_dir)
    except (OSError, NonRegularFileError) as exc:
        raise BackupError(
            f"sk8r: can't prepare backup folder `{backups_dir}`: {exc}.",
            message_id="core.09d",
        ) from exc

    backup_path = assert_safe_private_path(state_dir, backups_dir / f"{record_id}{suffix}", check_target=True)
    temp_backup = assert_safe_private_path(state_dir, backups_dir / f".{record_id}{suffix}.{uuid.uuid4().hex[:8]}.tmp", check_target=True)
    created = False
    try:
        fd = os.open(temp_backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        created = True
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        assert_safe_private_path(state_dir, backup_path, check_target=True)
        os.replace(temp_backup, backup_path)
        fsync_directory(backups_dir)
    except OSError as exc:
        if created:
            temp_backup.unlink(missing_ok=True)
        raise BackupError(
            f"sk8r: can't write backup `{backup_path}`: {exc}.",
            message_id="core.09d",
        ) from exc

    (verifier or verify_backup_file)(backup_path, payload, expected_digest)
    return backup_path


def backup_existing_file(
    backups_dir: Path,
    source_path: Path,
    record_id: str,
    before_snapshot: FileSnapshot,
    verifier: Callable[[Path, bytes, str], object] | None = None,
) -> Path:
    try:
        original_bytes = source_path.read_bytes()
    except OSError as exc:
        raise BackupError(
            f"sk8r: can't read `{source_path}` to create a backup: {exc}.",
            message_id="core.09c",
        ) from exc
    actual_digest = sha256_bytes(original_bytes)
    if len(original_bytes) != before_snapshot.size or (
        before_snapshot.sha256 is not None and actual_digest != before_snapshot.sha256
    ):
        raise ConcurrentChangeError(
            f"sk8r: `{source_path}` changed while sk8r was working; nothing was written. Run the command again.",
            message_id="core.09e",
        )
    return write_verified_backup(
        backups_dir,
        record_id,
        ".bak",
        original_bytes,
        actual_digest,
        verifier,
    )


def preserve_unfinished_bytes(unfinished_dir: Path, record_id: str, content: bytes) -> Path | None:
    state_dir = unfinished_dir.parent
    try:
        ensure_private_dir(state_dir, unfinished_dir)
    except (OSError, NonRegularFileError):
        return None
    preserved = assert_safe_private_path(state_dir, unfinished_dir / f"{record_id}.part", check_target=True)
    try:
        fd = os.open(preserved, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        return preserved
    except OSError:
        return None
