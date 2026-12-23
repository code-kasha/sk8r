"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: GPT-6.3 Astra
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path

from sk8r.core.errors import ConfirmationRequiredError, UndoError, UnsafePathError
from sk8r.core.paths import assert_safe_private_path
from sk8r.core.safewrite.snapshot import read_regular_bytes, sha256_bytes
from sk8r.core.undo.recovery import VALID_RECORD_ID_RE, RecoveryMarker, load_recovery_markers


def validate_record_id(record_id: str) -> str:
    if not record_id or record_id in (".", "..") or not VALID_RECORD_ID_RE.fullmatch(record_id):
        raise UndoError(
            f"sk8r: invalid recovery record ID `{record_id}`.",
            message_id="core.20k",
        )
    return record_id


def recovery_digest(markers: Iterable[RecoveryMarker]) -> str:
    entries = [
        {**asdict(marker), "marker_path": marker.marker_path.name}
        for marker in sorted(markers, key=lambda m: m.record_id)
    ]
    encoded = json.dumps(entries, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _select_markers(markers: tuple[RecoveryMarker, ...], record_ids: tuple[str, ...]) -> tuple[RecoveryMarker, ...]:
    by_id = {marker.record_id: marker for marker in markers}
    selected: dict[str, RecoveryMarker] = {}
    for raw_id in record_ids:
        record_id = validate_record_id(raw_id)
        if record_id not in by_id:
            raise UndoError(
                f"sk8r: no unresolved recovery marker found for `{record_id}`.",
                message_id="core.20k",
            )
        selected[record_id] = by_id[record_id]
    return tuple(selected.values())


def resolve_recovery_markers(
    unfinished_dir: Path,
    *,
    record_ids: tuple[str, ...] | None = None,
    resolve_all: bool = False,
    confirmed: bool = False,
    dry_run: bool = False,
    expect_digest: str | None = None,
    recorded_ids: set[str] | None = None,
) -> tuple[tuple[RecoveryMarker, ...], tuple[Path, ...], tuple[str, ...]]:
    markers, corrupt = load_recovery_markers(unfinished_dir, recorded_ids=recorded_ids)
    if not record_ids and not resolve_all and confirmed and not dry_run:
        raise UndoError(
            "sk8r: specify `--id <record_id>` or `--all` to resolve recovery markers.",
            message_id="core.20k",
        )
    targets = _select_markers(markers, record_ids) if record_ids else markers
    if expect_digest is not None and recovery_digest(targets) != expect_digest:
        raise UndoError(
            "sk8r: recovery markers changed since preview; nothing was cleared. Run `sk8r undo resolve --dry-run` again to review.",
            message_id="core.20k",
        )
    if not targets or dry_run:
        return targets, corrupt, ()
    if not confirmed:
        raise ConfirmationRequiredError(
            "sk8r: nothing changed. Inspect the unresolved recovery markers first with `--dry-run`, then confirm with `--yes` and `--id`, or with `--all --yes --expect-digest <digest>`.",
            message_id="core.08b",
        )
    if not record_ids and expect_digest is None:
        raise ConfirmationRequiredError(
            "sk8r: nothing changed. `--all` clears only markers you have reviewed: run `sk8r undo resolve --dry-run`, then add `--expect-digest <digest>` from its output.",
            message_id="core.08b",
        )
    state_dir = unfinished_dir.parent
    cleared_ids: list[str] = []
    for marker in targets:
        try:
            assert_safe_private_path(state_dir, marker.marker_path, check_target=True)
            if sha256_bytes(read_regular_bytes(marker.marker_path)) != marker.content_sha256:
                continue
            marker.marker_path.unlink()
            cleared_ids.append(marker.record_id)
        except (OSError, UnsafePathError):
            pass
    return targets, corrupt, tuple(cleared_ids)
