"""Per-worktree setup completion evidence; never execute project commands."""

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from sk8r.config import Config, Setup
from sk8r.git import GitError, PrivateLinkError, private_path, run_git_bytes
from sk8r.paths import PathError, resolve_inside, validate_relative
from sk8r.safewrite import SafeWriteError, read_regular


def snapshot(root: Path, entry: Setup) -> dict[str, object]:
    """Hash the declaration and input bytes, including absent optional lock files."""
    fields = asdict(entry)
    if entry.sqlite_database is None:
        fields.pop("sqlite_database")  # Keep existing dependency setup records valid.
    declaration = json.dumps(fields, default=str, sort_keys=True).encode()
    inputs = {}
    paths = set(entry.inputs)
    if entry.sqlite_database is not None:
        raw = run_git_bytes(
            ["ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", ":(glob)**/migrations/**/*.py"], root
        )
        for name in raw.decode("utf-8", errors="replace").split("\0"):
            if name:
                relative = validate_relative(name)
                if relative.is_relative_to(entry.dir):
                    paths.add(relative)
    for relative in sorted(paths):
        path = resolve_inside(root, relative)
        inputs[str(relative)] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    result: dict[str, object] = {"entry": hashlib.sha256(declaration).hexdigest(), "inputs": inputs}
    if entry.sqlite_database is not None:
        metadata = resolve_inside(root, entry.sqlite_database).stat()
        result["sqlite_file"] = [metadata.st_dev, metadata.st_ino]
    return result


def record_path(root: Path, profile: str, index: int) -> Path:
    """Ask Git for this worktree's private record directory."""
    return private_path(root, Path("setup") / f"{profile}-{index}.json")


def check_record_paths(config: Config, profile: str) -> None:
    """Check all evidence the profile can use, including entries after the first one."""
    if selected := config.run.get(profile):
        for index in range(len(selected.setup)):
            record_path(config.source.parent, profile, index)


def needed(root: Path, profile: str, index: int, entry: Setup) -> str | None:
    """Return a concrete reason completion cannot be established."""
    if entry.sqlite_database is not None:
        try:
            if not resolve_inside(root, entry.sqlite_database).is_file():
                return f"missing SQLite file: {entry.sqlite_database}"
        except (OSError, PathError):
            return f"unsafe SQLite path: {entry.sqlite_database}"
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
    except PrivateLinkError as exc:
        return str(exc)
    except (OSError, ValueError, GitError, SafeWriteError):
        return "never recorded"
    if old.get("entry") != current["entry"]:
        return "changed setup entry"
    if old.get("sqlite_file") != current.get("sqlite_file"):
        return "replaced SQLite file"
    if old.get("inputs") != current["inputs"]:
        return (
            "changed Django settings, dependencies or migrations"
            if entry.sqlite_database is not None
            else "changed input: " + ", ".join(str(p) for p in entry.inputs)
        )
    return None


def record(root: Path, profile: str, index: int, entry: Setup) -> None:
    """Atomically record a successfully completed entry."""
    path = record_path(root, profile, index)
    from sk8r.journal import read, write_file

    read(root)
    path.parent.mkdir(parents=True, exist_ok=True)

    write_file(
        root,
        path,
        read_regular(path),
        (json.dumps(snapshot(root, entry), sort_keys=True) + "\n").encode(),
        command="sk8r setup",
    )
