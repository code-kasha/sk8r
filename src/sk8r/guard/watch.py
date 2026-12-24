"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from sk8r.core.errors import Sk8rError
from sk8r.core.paths import (
    assert_safe_private_path,
    ensure_private_dir,
    is_link_or_reparse,
    resolve_state_dir,
)
from sk8r.core.safewrite.snapshot import new_record_id, sha256_bytes
from sk8r.guard.baseline import (
    compare_with_commit,
    parse_agreement_name,
    read_agreement_name,
    read_committed_files,
    read_project_file,
)

WATCH_STATE_FILE = "guard-watch.json"
_WATCH_LOCK_FILE = "guard-watch.lock"
_MAX_STATE_BYTES = 262_144
_STALE_LOCK_SECONDS = 5.0


def _resolve_agreement_name(root: Path) -> str:
    policy_path = root / "sk8r.toml"
    if not policy_path.is_symlink() and policy_path.is_file():
        return read_agreement_name(root)
    committed = read_committed_files(root, ("sk8r.toml",))
    if committed is not None and committed["sk8r.toml"].head is not None:
        return parse_agreement_name(committed["sk8r.toml"].head)
    return "AGENTS.md"


def _watched_names(root: Path, managed_files: Iterable[str]) -> tuple[str, ...]:
    names = ["sk8r.toml", _resolve_agreement_name(root), *managed_files]
    return tuple(dict.fromkeys(name.replace("\\", "/").strip("/") for name in names if name.strip()))


def _hash_normalized(data: bytes) -> str:
    return sha256_bytes(data.replace(b"\r\n", b"\n"))


def snapshot_rule_files(project_root: Path, managed_files: Iterable[str] = ()) -> dict[str, str | None]:
    root = Path(project_root).resolve(strict=False)
    snapshot: dict[str, str | None] = {}
    for rel in _watched_names(root, managed_files):
        target = root.joinpath(*rel.split("/"))
        if is_link_or_reparse(target):
            snapshot[rel] = "link"
            continue
        if not target.is_file():
            snapshot[rel] = None
            continue
        try:
            snapshot[rel] = _hash_normalized(target.read_bytes())
        except OSError:
            snapshot[rel] = "unreadable"
    return snapshot


def _state_file(project_root: Path) -> Path | None:
    try:
        state_dir = resolve_state_dir(project_root)
        ensure_private_dir(state_dir)
        target = state_dir / WATCH_STATE_FILE
        assert_safe_private_path(state_dir, target)
        return target
    except (Sk8rError, OSError):
        return None


@contextmanager
def _watch_lock(state_path: Path | None) -> Iterator[None]:
    if state_path is None:
        yield
        return
    lock_path = state_path.parent / _WATCH_LOCK_FILE
    acquired = False
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            acquired = True
            break
        except FileExistsError:
            try:
                if time.time() - lock_path.stat().st_mtime > _STALE_LOCK_SECONDS:
                    lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            time.sleep(0.01)
        except OSError:
            break
    try:
        yield
    finally:
        if acquired:
            try:
                lock_path.unlink(missing_ok=True)
            except OSError:
                pass


def _write_state(path: Path, snapshot: dict[str, str | None]) -> bool:
    payload = json.dumps({"files": snapshot}, sort_keys=True).encode("utf-8")
    stage = path.parent / f".guard-watch-{new_record_id('gw')}.tmp"
    try:
        fd = os.open(stage, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
    except OSError:
        stage.unlink(missing_ok=True)
        return False
    for attempt in range(4):
        try:
            os.replace(stage, path)
            return True
        except OSError:
            if attempt == 3:
                stage.unlink(missing_ok=True)
                return False
            time.sleep(0.01)
    return False


def _read_state(path: Path) -> dict[str, str | None] | None:
    try:
        raw = path.read_bytes()
        if len(raw) > _MAX_STATE_BYTES:
            return None
        parsed = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(parsed, dict):
        return None
    files = parsed.get("files")
    if not isinstance(files, dict):
        return None
    if not all(isinstance(k, str) and (v is None or isinstance(v, str)) for k, v in files.items()):
        return None
    return files


def _commit_baseline(project_root: Path, names: Iterable[str]) -> dict[str, str | None] | None:
    committed = read_committed_files(project_root, names)
    if committed is None:
        return None
    return {
        rel: (_hash_normalized(entry.head) if entry.head is not None else None)
        for rel, entry in committed.items()
    }


def record_rule_state(project_root: Path, managed_files: Iterable[str] = ()) -> bool:
    state_path = _state_file(project_root)
    if state_path is None:
        return False
    with _watch_lock(state_path):
        return _write_state(state_path, snapshot_rule_files(project_root, managed_files))


def check_rule_changes(project_root: Path, managed_files: Iterable[str] = ()) -> tuple[str, ...]:
    root = Path(project_root).resolve(strict=False)
    state_path = _state_file(root)
    with _watch_lock(state_path):
        current = snapshot_rule_files(root, managed_files)
        previous = _read_state(state_path) if state_path is not None else None
        from_commit = previous is None
        if from_commit:
            previous = _commit_baseline(root, current.keys())
        if state_path is not None:
            _write_state(state_path, current)
    if previous is None:
        return ()
    all_keys = dict.fromkeys((*previous.keys(), *current.keys()))
    if from_commit:
        return tuple(
            key
            for key in all_keys
            if previous.get(key) is not None and previous.get(key) != current.get(key)
        )
    return tuple(key for key in all_keys if previous.get(key) != current.get(key))


def check_session_rules(project_root: Path) -> tuple[str, ...]:
    root = Path(project_root).resolve(strict=False)
    policy_path = root / "sk8r.toml"
    has_disk_policy = not policy_path.is_symlink() and policy_path.is_file()
    if has_disk_policy:
        agreement = read_agreement_name(root)
        committed = read_committed_files(root, ("sk8r.toml", agreement))
    else:
        head_only = read_committed_files(root, ("sk8r.toml",))
        if head_only is None or head_only["sk8r.toml"].head is None:
            return ()
        agreement = parse_agreement_name(head_only["sk8r.toml"].head)
        committed = read_committed_files(root, ("sk8r.toml", agreement))
    if committed is None:
        return ()
    changed: list[str] = []
    for rel, kind in (("sk8r.toml", "policy"), (agreement, "agreement")):
        target = root.joinpath(*rel.split("/"))
        project_file, issue = read_project_file(root, target, kind=kind)
        if issue is not None or project_file is None:
            changed.append(rel)
            continue
        if compare_with_commit(project_file, committed, kind=kind) is not None:
            changed.append(rel)
    return tuple(changed)
