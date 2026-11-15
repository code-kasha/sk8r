"""Per-worktree reversal evidence and conservative, newest-first undo."""

import base64
import hashlib
import json
import shutil
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sk8r.git import run_git
from sk8r.safewrite import SafeWriteError, read_regular, replace_file
from sk8r.t3settings import owned, settings_path, write


class JournalError(ValueError):
    """Invalid persisted data; refuse to write."""


def location(root: Path) -> Path:
    """Resolve the journal through Git, including linked worktrees."""
    return root / run_git(["rev-parse", "--git-path", "sk8r/journal.json"], root).strip()


def read(root: Path) -> tuple[bytes | None, list[dict[str, Any]]]:
    """Read journal entries without creating anything."""
    raw = read_regular(location(root))
    entries = json.loads(raw) if raw is not None else []
    if not isinstance(entries, list):
        raise JournalError("invalid sk8r journal")
    return raw, entries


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
    read(root)  # Refuse malformed journal data before changing the destination.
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


def undo(root: Path, *, dry_run: bool = False, yes: bool = False, t3_settings: Path | None = None) -> int:
    """Show the complete reversal plan, confirm, and retain skipped evidence."""
    raw, entries = read(root)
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
    remaining = list(entries)
    for entry in reversed(entries):
        path = Path(entry["path"])
        try:
            kind = entry["kind"]
            if kind == "t3-entries":
                if path != settings_path(t3_settings):
                    raise ValueError("settings path differs; pass --t3-settings")
                current = read_regular(path)
                data = json.loads(current or b"{}")
                if not isinstance(data, dict):
                    raise JournalError("invalid settings object; left alone")
                original = json.loads(Path(entry["previous"]).read_bytes()) if entry["previous"] else {}
                project = entry["project"]
                expected = json.loads(base64.b64decode(entry["written"]))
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
                    shutil.rmtree(path)
            else:
                # Only repository files and private setup evidence may be reversed.
                private = location(root).parent / "setup"
                hooks = Path(run_git(["rev-parse", "--git-path", "hooks"], root).strip())
                hook = (root / hooks / "pre-commit").absolute()
                if (
                    not path.is_relative_to(root)
                    and not path.is_relative_to(private)
                    and not (entry.get("command") == "sk8r pack init" and path == hook)
                ):
                    raise ValueError("file outside repository")
                for ancestor in path.parents:
                    if ancestor == root or ancestor == private.parent:
                        break
                    status = ancestor.lstat()
                    if ancestor.is_symlink() or getattr(status, "st_file_attributes", 0) & 0x400:
                        raise ValueError("symlinked file parent; left alone")
                current = read_regular(path)
                expected = base64.b64decode(entry["written"]) if entry["written"] is not None else None
                previous = Path(entry["previous"]).read_bytes() if entry["previous"] else None
                if kind == "appended":
                    tail = base64.b64decode(entry["appended"])
                    if current is None or not current.endswith(tail):
                        raise ValueError("changed since; left alone")
                    replace_file(path, current, current[: -len(tail)] if tail else current)
                else:
                    matches = (
                        current is not None and hashlib.sha256(current).hexdigest() == entry["sha256"]
                        if "sha256" in entry
                        else current == expected
                    )
                    if not matches:
                        raise ValueError("changed since; left alone")
                    if kind == "env-modified":
                        assert current is not None
                        count = entry["appended_bytes"]
                        restored = current[:-count] if count else current
                        for start, length, prior in reversed(entry["edits"]):
                            restored = restored[:start] + base64.b64decode(prior) + restored[start + length :]
                        replace_file(path, current, restored)
                    elif previous is None:
                        path.unlink(missing_ok=True)
                    else:
                        replace_file(path, current, previous)
            remaining.remove(entry)
        except (OSError, ValueError, SafeWriteError) as exc:
            print(f"{path}: {exc}")
        # Persist each successful reversal so a later failure cannot replay it.
        new_raw = (json.dumps(remaining, indent=2) + "\n").encode()
        replace_file(location(root), raw, new_raw)
        raw = new_raw
        if entry not in remaining and entry.get("previous"):
            saved = Path(entry["previous"])
            if saved.parent == location(root).parent / "journal":
                saved.unlink(missing_ok=True)
    return 1 if remaining else 0
