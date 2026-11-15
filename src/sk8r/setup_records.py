"""Per-worktree setup completion evidence; never execute project commands."""

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from sk8r.config import Setup
from sk8r.git import GitError, run_git
from sk8r.paths import resolve_inside
from sk8r.safewrite import SafeWriteError, read_regular


def snapshot(root: Path, entry: Setup) -> dict[str, object]:
    """Hash the declaration and input bytes, including absent optional lock files."""
    declaration = json.dumps(asdict(entry), default=str, sort_keys=True).encode()
    inputs = {}
    for relative in entry.inputs:
        path = resolve_inside(root, relative)
        inputs[str(relative)] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    return {"entry": hashlib.sha256(declaration).hexdigest(), "inputs": inputs}


def record_path(root: Path, profile: str, index: int) -> Path:
    """Ask Git for this worktree's private record directory."""
    folder = Path(run_git(["rev-parse", "--git-path", "sk8r/setup"], root).strip())
    return (root / folder) / f"{profile}-{index}.json"


def needed(root: Path, profile: str, index: int, entry: Setup) -> str | None:
    """Return a concrete reason completion cannot be established."""
    missing = [str(p) for p in entry.ready if not resolve_inside(root, p).exists()]
    if missing:
        return "missing ready paths: " + ", ".join(missing)
    try:
        path = record_path(root, profile, index)
        raw = read_regular(path)
        if raw is None:
            return "never recorded"
        old = json.loads(raw)
        if not isinstance(old, dict):
            return "never recorded"
        current = snapshot(root, entry)
    except (OSError, ValueError, GitError, SafeWriteError):
        return "never recorded"
    if old.get("entry") != current["entry"]:
        return "changed setup entry"
    if old.get("inputs") != current["inputs"]:
        return "changed input: " + ", ".join(str(p) for p in entry.inputs)
    return None


def record(root: Path, profile: str, index: int, entry: Setup) -> None:
    """Atomically record a successfully completed entry."""
    path = record_path(root, profile, index)
    path.parent.mkdir(parents=True, exist_ok=True)
    from sk8r.journal import write_file

    write_file(
        root,
        path,
        read_regular(path),
        (json.dumps(snapshot(root, entry), sort_keys=True) + "\n").encode(),
        command="sk8r setup",
    )
