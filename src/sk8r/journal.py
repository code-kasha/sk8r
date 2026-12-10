"""Per-worktree reversal evidence and conservative, newest-first undo."""

import base64
import hashlib
import json
import os
import shutil
import stat
import sys
import uuid
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from sk8r.git import private_path, run_git
from sk8r.safewrite import SafeWriteError, read_regular, replace_file
from sk8r.t3settings import load as load_settings
from sk8r.t3settings import owned, settings_path, write


class JournalError(ValueError):
    """Invalid persisted data; refuse to write."""


def location(root: Path) -> Path:
    """Locate the index and check its companion folder before any journalled operation."""
    return private_path(root, "journal").with_name("journal.json")


def read(root: Path) -> tuple[bytes | None, list[dict[str, Any]]]:
    """Read journal entries without creating anything."""
    raw = read_regular(location(root))
    entries = json.loads(raw) if raw is not None else []
    if not isinstance(entries, list):
        raise JournalError("invalid sk8r journal")
    return raw, entries


def check_writable(root: Path) -> None:
    """Validate the journal and probe both write directories without leaving files behind."""
    try:
        read(root)
        folder = location(root).parent
        with ExitStack() as cleanup:
            for directory in (folder, folder / "journal"):
                try:
                    directory.mkdir()
                except FileExistsError:
                    if not directory.is_dir():
                        raise
                else:
                    cleanup.callback(directory.rmdir)
                with NamedTemporaryFile(dir=directory, prefix=".sk8r-probe-") as probe:
                    probe.write(b"sk8r")
                    probe.flush()
    except OSError as exc:
        raise SafeWriteError(
            "Cannot write undo history in the project's .git folder. "
            "Allow your chat to write in the project, including .git, or run the command in a terminal."
        ) from exc


def record(
    root: Path,
    path: Path,
    kind: str,
    old: bytes | None = None,
    new: bytes | None = None,
    *,
    command: str = "sk8r",
    **details: Any,
) -> None:
    """Add reversal evidence; future steps can supply additional kinds and fields."""
    raw, entries = read(root)
    target = location(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    previous = None
    if old is not None:
        folder = target.parent / "journal"
        folder.mkdir(exist_ok=True)
        saved = folder / (uuid.uuid4().hex + ".bin")
        with saved.open("xb") as handle:
            handle.write(old)
        previous = str(saved)
    entries.append(
        dict(
            time=datetime.now(UTC).isoformat(),
            command=command,
            path=str(path.absolute()),
            kind=kind,
            previous=previous,
            written=base64.b64encode(new).decode() if new is not None else None,
            **details,
        )
    )
    replace_file(target, raw, (json.dumps(entries, indent=2) + "\n").encode())


def write_file(root: Path, path: Path, old: bytes | None, new: bytes, *, command: str) -> None:
    """Write a file and record the exact before and after bytes."""
    if old == new:
        return
    check_writable(root)
    replace_file(path, old, new)
    kind = "created" if old is None else "appended" if new.startswith(old) else "modified"
    record(
        root,
        path,
        kind,
        old,
        new,
        command=command,
        appended=base64.b64encode(new[len(old) :]).decode() if old is not None and kind == "appended" else None,
    )


def _matches_written(entry: dict[str, Any], current: bytes | None) -> bool:
    if "sha256" in entry:
        return current is not None and hashlib.sha256(current).hexdigest() == entry["sha256"]
    expected = base64.b64decode(entry["written"]) if entry["written"] is not None else None
    if current == expected:
        return True
    refreshes = entry.get("pack_refreshes", ())
    return bool(refreshes and current is not None and hashlib.sha256(current).hexdigest() in refreshes)


def record_pack_refresh(root: Path, path: Path, old: bytes, new: bytes) -> None:
    """Extend the adoption entry only when the refresh starts from known sk8r bytes."""
    raw, entries = read(root)
    entry = next((item for item in reversed(entries) if Path(item["path"]) == path), None)
    if (
        entry is None
        or entry.get("command") != "sk8r pack init"
        or entry["kind"] not in ("created", "modified")
        or not _matches_written(entry, old)
    ):
        return
    digest = hashlib.sha256(new).hexdigest()
    refreshes = entry.setdefault("pack_refreshes", [])
    if digest not in refreshes:
        # Record before replacing the pack. Retain earlier evidence in case the replace fails.
        refreshes.append(digest)
        replace_file(location(root), raw, (json.dumps(entries, indent=2) + "\n").encode())


def safe_directory(root: Path, path: Path) -> None:
    """Reject traversal, repository roots, links and junctions before recursion."""
    if not path.is_relative_to(root) or path == root or ".git" in path.relative_to(root).parts:
        raise ValueError("unsafe setup directory")
    for part in (path, *path.parents):
        if part == root:
            break
        status = part.lstat()
        if part.is_symlink() or getattr(status, "st_file_attributes", 0) & 0x400:
            raise ValueError("symlinked setup directory")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("setup directory outside repository")


def directory_fingerprint(directory: Path) -> str:
    """Hash the tree's relative paths, kinds, modes and contents without following links."""
    tree = hashlib.sha256()
    pending = [directory]
    while pending:
        path = pending.pop()
        status = path.lstat()
        mode = status.st_mode
        if stat.S_ISLNK(mode) or getattr(status, "st_file_attributes", 0) & 0x400:
            kind, contents = "link", os.readlink(path)
        elif stat.S_ISDIR(mode):
            kind, contents = "directory", ""
            pending.extend(sorted(path.iterdir(), key=lambda child: child.name, reverse=True))
        elif stat.S_ISREG(mode):
            kind = "file"
            with path.open("rb") as handle:
                contents = hashlib.file_digest(handle, "sha256").hexdigest()
        else:
            raise ValueError(f"{path} is a special file")
        if path == directory and kind != "directory":
            raise ValueError(f"{directory} is no longer a directory")
        node = (path.relative_to(directory).as_posix(), kind, stat.S_IMODE(mode), contents)
        tree.update(json.dumps(node, separators=(",", ":")).encode("ascii") + b"\n")
    return tree.hexdigest()


def undo(root: Path, *, dry_run: bool = False, yes: bool = False, t3_settings: Path | None = None) -> int:
    """Show the complete reversal plan, confirm, and retain skipped evidence."""
    raw, entries = read(root)
    private = location(root).parent
    for entry in entries:
        # Check private evidence for the whole undo before applying its newest entry.
        target = Path(entry["path"])
        if target.is_relative_to(private):
            private_path(root, target.relative_to(private))
        if saved := entry.get("previous"):
            previous = Path(saved)
            if previous.parent != private / "journal":
                raise JournalError(f"{previous} is outside this worktree's saved undo history")
            private_path(root, previous.relative_to(private))
    if dry_run or not yes:
        for entry in reversed(entries):
            print(f"Undo {entry['kind']}: {entry['path']}")
    if dry_run or not entries:
        return 0
    if not yes:
        try:
            confirmed = sys.stdin.isatty() and input("Reverse these changes? [y/N] ").lower().strip() in ("yes", "y")
        except EOFError:
            confirmed = False
        if not confirmed:
            print("sk8r: confirmation required; use --yes.", file=sys.stderr)
            return 1
    check_writable(root)
    remaining = list(entries)
    folder_kinds = {"dir-created", "empty-dir-created"}
    blocked: dict[Path, bool] = {}
    for entry in reversed(entries):
        path = Path(entry["path"])
        kind = entry["kind"]
        folder = kind in folder_kinds
        if path in blocked or any(
            (folder and other.is_relative_to(path)) or (other_is_folder and path.is_relative_to(other))
            for other, other_is_folder in blocked.items()
        ):
            blocked[path] = folder or blocked.get(path, False)
            print(f"Left in place: {path} ({kind}). A newer overlapping change could not be reversed.")
            continue
        try:
            if kind == "t3-entries":
                if path != settings_path(t3_settings):
                    raise ValueError("settings path differs; pass --t3-settings")
                current = read_regular(path)
                # The whole layout is checked before anything changes, so undo never stops partway in a file.
                data = load_settings(current)
                original = load_settings(Path(entry["previous"]).read_bytes()) if entry["previous"] else {}
                project = entry["project"]
                expected = load_settings(base64.b64decode(entry["written"]))
                prior_settings = original.get("projectSettingsOverrides", {}).get(project, {})
                expected_settings = expected.get("projectSettingsOverrides", {}).get(project, {})
                current_settings = data.get("projectSettingsOverrides", {}).get(project, {})
                for field in ("defaultModelSelection", "defaultThreadEnvMode"):
                    if expected_settings.get(field) == prior_settings.get(field):
                        continue
                    if current_settings.get(field) != expected_settings.get(field):
                        raise ValueError("project defaults changed since; left alone")
                    if field in prior_settings:
                        current_settings[field] = prior_settings[field]
                    else:
                        current_settings.pop(field, None)
                # Restore the original container shape when possible, retaining unrelated edits.
                for key in ("projectScriptOverrides", "projectSettingsOverrides"):
                    mapping = data.get(key, {})
                    if not isinstance(mapping, dict):
                        raise JournalError("invalid settings mapping; left alone")
                    container = mapping.get(project, {}) if key == "projectSettingsOverrides" else mapping
                    slot = "defaultProjectScripts" if key == "projectSettingsOverrides" else project
                    if not isinstance(container, dict):
                        raise JournalError("invalid project settings; left alone")
                    items = container.get(slot, [])
                    if not isinstance(items, list):
                        raise JournalError("invalid scripts list; left alone")
                    actual = [s for s in items if owned(s)]
                    if actual != entry["scripts"]:
                        raise ValueError("changed since; left alone")
                    restored = [s for s in items if not owned(s)]
                    prior_map = original.get(key, {})
                    prior_container = prior_map.get(project, {}) if key == "projectSettingsOverrides" else prior_map
                    for position, script in enumerate(prior_container.get(slot, [])):
                        if owned(script):
                            restored.insert(min(position, len(restored)), script)
                    container[slot] = restored
                    if not container[slot]:
                        prior_map = original.get(key, {})
                        prior_container = prior_map.get(project, {}) if key == "projectSettingsOverrides" else prior_map
                        if slot not in prior_container:
                            container.pop(slot)
                    if key == "projectSettingsOverrides" and not container and project not in original.get(key, {}):
                        mapping.pop(project, None)
                    if not mapping and key not in original:
                        data.pop(key, None)
                previous = Path(entry["previous"]).read_bytes() if entry["previous"] else None
                if data == original and previous is not None:
                    new = previous
                else:
                    new = (
                        json.dumps(data, indent=2, ensure_ascii=False)
                        + ("\n" if current and current.endswith(b"\n") else "")
                    ).encode()
                if previous is None and not data:
                    from sk8r.t3settings import backup

                    backup(path, current)
                    if read_regular(path) != current:
                        raise ValueError("changed since; left alone")
                    path.unlink(missing_ok=True)
                else:
                    write(path, current, new)
            elif kind == "empty-dir-created":
                if path.is_symlink():
                    raise ValueError("linked directory; left alone")
                path.rmdir()  # Only remove empty adoption directories, never user content.
            elif kind == "dir-created":
                if path.exists() or path.is_symlink():
                    safe_directory(root, path)
                    if "tree_sha256" in entry:
                        if directory_fingerprint(path) != entry["tree_sha256"]:
                            raise ValueError(
                                "its contents changed after setup. Delete it yourself if you don't need what is inside"
                            )
                        shutil.rmtree(path)
                    else:
                        if any(path.iterdir()):
                            raise ValueError(
                                "the undo record has no fingerprint for this non-empty folder. "
                                "Delete it yourself if you don't need what is inside"
                            )
                        path.rmdir()
            else:
                # Only repository files and private setup evidence may be reversed.
                setup = private / "setup"
                hooks = Path(run_git(["rev-parse", "--git-path", "hooks"], root).strip())
                hook = (root / hooks / "pre-commit").absolute()
                if (
                    not path.is_relative_to(root)
                    and not path.is_relative_to(setup)
                    and not (entry.get("command") == "sk8r pack init" and path == hook)
                ):
                    raise ValueError("file outside repository")
                for ancestor in path.parents:
                    if ancestor == root or ancestor == private:
                        break
                    status = ancestor.lstat()
                    if ancestor.is_symlink() or getattr(status, "st_file_attributes", 0) & 0x400:
                        raise ValueError("symlinked file parent; left alone")
                current = read_regular(path)
                previous = Path(entry["previous"]).read_bytes() if entry["previous"] else None
                if kind == "appended":
                    tail = base64.b64decode(entry["appended"])
                    if current is None or not current.endswith(tail):
                        raise ValueError("changed since; left alone")
                    replace_file(path, current, current[: -len(tail)] if tail else current)
                else:
                    if not _matches_written(entry, current):
                        raise ValueError("changed since; left alone")
                    if kind == "env-modified":
                        assert current is not None
                        count = entry["appended_bytes"]
                        restored = current[:-count] if count else current
                        for start, length, prior in reversed(entry["edits"]):
                            restored = restored[:start] + base64.b64decode(prior) + restored[start + length :]
                        replace_file(path, current, restored)
                    elif previous is None:
                        if read_regular(path) != current:
                            raise ValueError("changed while sk8r was working")
                        path.unlink(missing_ok=True)
                    else:
                        replace_file(path, current, previous)
        except (OSError, ValueError, SafeWriteError) as exc:
            blocked[path] = folder
            print(f"Left in place: {path} ({kind}). {exc}")
            continue
        print(f"Reversed {kind}: {path}")
        remaining.remove(entry)
        # Persist each successful reversal so a later failure cannot replay it.
        new_raw = (json.dumps(remaining, indent=2) + "\n").encode()
        replace_file(location(root), raw, new_raw)
        raw = new_raw
        if entry.get("previous"):
            saved = Path(entry["previous"])
            if saved.parent == location(root).parent / "journal":
                saved.unlink(missing_ok=True)
    print(
        f"Undo took back {len(entries) - len(remaining)} of {len(entries)} recorded changes. "
        f"It left {len(remaining)} in place."
    )
    return 1 if remaining else 0
