"""Named folders and checkpoints for general projects (DESIGN "Phase 8: general projects").

A project declares folders it owns outside its repository (``[folders.<name>]``: saves,
settings, mod files). ``sk8r checkpoint save`` copies the files their patterns cover into a
dated checkpoint folder outside the project, hashing each file while reading it and again
after writing it. A checkpoint is *reliable* only when every folder in it is complete and its
files still match the recorded list. The backup gate (D39) builds on that: a project is
*protected* when a reliable checkpoint covers each declared folder, and *current* when the live
files still match it. ``sk8r checkpoint guard`` exits 0 only then.

Nothing here changes a declared folder; replacing live files is ``sk8r.switch`` (Step 8.4).
Standard library only, no network.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO

from sk8r import __version__
from sk8r.config import Config, FolderSpec, load_config
from sk8r.git import find_root
from sk8r.patterns import matches_any

CHECKPOINT_VERSION = 1
_CHUNK = 1 << 20
_REPARSE_POINT = 0x400
_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_STAMP = "%Y%m%dT%H%M%SZ"
_SAVED_GAMES = "4C5C32FF-BB9D-43B0-B5B4-2D72E54EAAA4"
_DOCUMENTS = "FDD39AD0-238F-46AF-ADB4-6C85480369C7"


class CheckpointError(ValueError):
    """A checkpoint cannot be planned, made or read; nothing was changed."""


# --- where things are --------------------------------------------------------


def _known_folder(guid: str) -> Path | None:
    """A Windows known folder (it follows redirection, such as Documents moved to OneDrive)."""
    if sys.platform != "win32":
        return None
    import ctypes
    import uuid
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [  # ctypes reads this as the layout
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    value = uuid.UUID(guid)
    data4 = (ctypes.c_ubyte * 8)(*value.bytes[8:])
    folder_id = GUID(value.fields[0], value.fields[1], value.fields[2], data4)
    found = ctypes.c_wchar_p()
    windll = ctypes.windll
    if windll.shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(found)) != 0:
        return None
    try:
        return Path(found.value) if found.value else None
    finally:
        windll.ole32.CoTaskMemFree(found)


def base_dirs() -> dict[str, Path | None]:
    """Each known base on this platform; ``None`` where the platform has no such folder."""
    home = Path.home()
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        local = os.environ.get("LOCALAPPDATA")
        return {
            "home": home,
            "documents": _known_folder(_DOCUMENTS) or home / "Documents",
            "appdata": Path(appdata) if appdata else home / "AppData" / "Roaming",
            "localappdata": Path(local) if local else home / "AppData" / "Local",
            "saved_games": _known_folder(_SAVED_GAMES) or home / "Saved Games",
        }
    if sys.platform == "darwin":
        support = home / "Library" / "Application Support"
        return {
            "home": home,
            "documents": home / "Documents",
            "appdata": support,
            "localappdata": support,
            "saved_games": None,
        }
    config = os.environ.get("XDG_CONFIG_HOME")
    data = os.environ.get("XDG_DATA_HOME")
    return {
        "home": home,
        "documents": home / "Documents",
        "appdata": Path(config) if config else home / ".config",
        "localappdata": Path(data) if data else home / ".local" / "share",
        "saved_games": None,
    }


def _absolute(text: str) -> Path:
    return Path(text).expanduser() if text.startswith("~/") else Path(text)


@dataclass(frozen=True)
class Resolved:
    """A declared folder on this machine: where it is, where that came from, and any problem."""

    spec: FolderSpec
    path: Path | None
    source: str  # "sk8r.toml" or the defaults file
    problem: str | None = None


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
    except ValueError:
        return False
    return True


def _norm(path: Path) -> Path:
    return Path(os.path.normcase(os.path.abspath(path)))


def resolve_folders(root: Path, config: Config, user: dict[str, Any] | None = None) -> list[Resolved]:
    """Find each declared folder on this machine and check it is safe to copy from.

    Refused: a missing folder, the home folder itself, a drive root, the project or a folder
    inside it, and a folder that contains the project. A per-machine path in the user's
    ``defaults.toml`` (``[folders."<project>".<name>] path``) wins over ``sk8r.toml``.
    """
    from sk8r.defaults import defaults_path, load

    user = load() if user is None else user
    overrides = user.get("folders", {}).get(config.project.name, {})
    bases = base_dirs()
    project = _norm(root)
    result = []
    for name, spec in config.folders.items():
        source = "sk8r.toml"
        problem = None
        path: Path | None
        if name in overrides:
            path, source = _absolute(overrides[name]), str(defaults_path())
        elif spec.base is not None:
            base = bases.get(spec.base)
            path = base.joinpath(*spec.path.split("/")) if base is not None else None
            if base is None:
                problem = f"base {spec.base} does not exist on this platform; set a path in your defaults.toml"
        else:
            path = _absolute(spec.path)
        if path is not None and problem is None:
            where = _norm(path)
            if not path.is_dir():
                problem = f"{path} is not a folder on this machine"
            elif where == _norm(Path.home()) or where == Path(where.anchor):
                problem = f"{path} is a home folder or a drive root; name a folder inside it"
            elif _inside(where, project) or _inside(project, where):
                problem = f"{path} overlaps the project; Git already keeps the project's files"
        result.append(Resolved(spec, path, source, problem))
    return result


def checkpoints_dir(root: Path, config: Config, user: dict[str, Any] | None = None) -> Path:
    """``[checkpoints] dir`` as is; else the defaults file's ``dir``/<project>; else sk8r's user folder.

    Never inside the project or inside a declared folder (a checkpoint would copy itself).
    """
    from sk8r.defaults import defaults_path, load

    user = load() if user is None else user
    if config.checkpoints_dir:
        target = _absolute(config.checkpoints_dir)
    elif user.get("checkpoints.dir"):
        target = _absolute(str(user["checkpoints.dir"])) / config.project.name
    else:
        target = defaults_path().parent / "checkpoints" / config.project.name
    where = _norm(target)
    if _inside(where, _norm(root)):
        raise CheckpointError(f"checkpoints go outside the project; {target} is inside it")
    for folder in resolve_folders(root, config, user):
        if folder.path is not None and (_inside(where, _norm(folder.path)) or _inside(_norm(folder.path), where)):
            raise CheckpointError(f"checkpoint folder {target} overlaps the declared folder {folder.spec.name}")
    return target


# --- reading the live folders ------------------------------------------------


def is_link(entry: os.DirEntry[str] | Path) -> bool:
    """Whether this is a symbolic link, junction or other reparse point."""
    info = entry.stat(follow_symlinks=False) if isinstance(entry, os.DirEntry) else entry.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & _REPARSE_POINT)


@dataclass
class Scan:
    """The files a folder's patterns cover, with sizes and modification times; links are listed, not followed."""

    files: dict[str, tuple[int, int]] = field(default_factory=dict)  # posix path -> (size, mtime_ns)
    links: list[str] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)

    @property
    def size(self) -> int:
        """Bytes covered."""
        return sum(size for size, _ in self.files.values())


def scan(folder: Path, spec: FolderSpec) -> Scan:
    """Walk ``folder`` once, keeping the files ``include`` covers and ``exclude`` does not."""
    result = Scan()
    pending = [(folder, "")]
    while pending:
        current, prefix = pending.pop()
        try:
            entries = sorted(os.scandir(current), key=lambda e: e.name)
        except OSError:
            result.unreadable.append(prefix or ".")
            continue
        for entry in entries:
            relative = f"{prefix}{entry.name}"
            try:
                link = is_link(entry)
                covered = matches_any(spec.include, relative) and not matches_any(spec.exclude, relative)
                if link:  # recorded when covered, never followed
                    result.links += [relative] if covered else []
                elif entry.is_dir(follow_symlinks=False):
                    pending.append((Path(entry.path), relative + "/"))
                elif entry.is_file(follow_symlinks=False) and covered:
                    info = entry.stat(follow_symlinks=False)
                    result.files[relative] = (info.st_size, info.st_mtime_ns)
            except OSError:
                result.unreadable.append(relative)
    return result


def hash_file(path: Path) -> str:
    """A file's SHA-256."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _open_source(path: Path) -> BinaryIO:
    """Open a file to copy; tests patch this to simulate a file locked by another program."""
    return path.open("rb")


def copy_verified(source: Path, target: Path) -> tuple[str, int, int]:
    """Copy one file, hashing while reading, then read the copy back and compare.

    Returns ``(sha256, size, mtime_ns)`` of what was copied. Raises ``OSError`` when the source
    cannot be read (for example, locked by a running program), and ``CheckpointError`` when it
    changed while being read or the copy does not read back the same.
    """
    before = source.stat()
    digest = hashlib.sha256()
    target.parent.mkdir(parents=True, exist_ok=True)
    with _open_source(source) as reader, target.open("xb") as writer:
        while chunk := reader.read(_CHUNK):
            digest.update(chunk)
            writer.write(chunk)
        writer.flush()
        os.fsync(writer.fileno())
    after = source.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise CheckpointError("changed while it was copied")
    os.utime(target, ns=(after.st_atime_ns, after.st_mtime_ns))
    sha = digest.hexdigest()
    if hash_file(target) != sha:
        raise CheckpointError("the copy does not read back the same")
    return sha, after.st_size, after.st_mtime_ns


# --- checkpoints on disk -----------------------------------------------------


@dataclass(frozen=True)
class Checkpoint:
    """A checkpoint folder and its ``checkpoint.json``."""

    path: Path
    data: dict[str, Any]

    @property
    def label(self) -> str:
        """The label given at save time."""
        return str(self.data["label"])

    @property
    def created(self) -> str:
        """When it was made, UTC, ISO 8601 to the second."""
        return str(self.data["created"])[:19] + "Z"

    @property
    def complete(self) -> bool:
        """Whether every folder was copied whole."""
        return all(folder["status"] == "complete" for folder in self.data["folders"].values())

    def entries(self, folder: str | None = None) -> list[dict[str, Any]]:
        """The listed files, of one folder or all."""
        return [e for e in self.data["entries"] if folder is None or e["folder"] == folder]


def read_checkpoint(path: Path) -> Checkpoint:
    """Read ``checkpoint.json`` in ``path``; refuse anything that is not a version-1 checkpoint."""
    try:
        data = json.loads((path / "checkpoint.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CheckpointError(f"{path} has no readable checkpoint.json: {exc}") from exc
    if not isinstance(data, dict) or data.get("checkpoint_version") != CHECKPOINT_VERSION:
        raise CheckpointError(f"{path}: not a version {CHECKPOINT_VERSION} sk8r checkpoint")
    return Checkpoint(path, data)


def list_checkpoints(directory: Path) -> tuple[list[Checkpoint], list[str]]:
    """Every finished checkpoint in ``directory``, newest first, and problems with the rest."""
    found: list[Checkpoint] = []
    problems: list[str] = []
    if not directory.is_dir():
        return found, problems
    for child in sorted(directory.iterdir(), reverse=True):
        if not child.is_dir():
            continue
        if child.name.endswith(".partial"):
            problems.append(f"{child.name}: unfinished (an interrupted save); it is not a checkpoint")
            continue
        try:
            found.append(read_checkpoint(child))
        except CheckpointError as exc:
            problems.append(str(exc))
    found.sort(key=lambda c: (str(c.data["created"]), c.path.name), reverse=True)
    return found, problems


def find(directory: Path, label: str | None) -> Checkpoint:
    """The newest checkpoint with ``label`` (or the newest of all when ``label`` is ``None``)."""
    checkpoints, _ = list_checkpoints(directory)
    for checkpoint in checkpoints:
        if label is None or checkpoint.label == label or checkpoint.path.name == label:
            return checkpoint
    raise CheckpointError(f"no checkpoint {label!r} in {directory}" if label else f"no checkpoints in {directory}")


def verify(checkpoint: Checkpoint, *, quick: bool = False, folders: tuple[str, ...] | None = None) -> list[str]:
    """Problems with a checkpoint's files against its list; empty means they match.

    ``quick`` checks presence and sizes; otherwise every file is hashed again. Files in the
    checkpoint that are not listed are problems too.
    """
    problems = []
    names = folders or tuple(checkpoint.data["folders"])
    for name in names:
        if name not in checkpoint.data["folders"]:
            problems.append(f"{name}: not in this checkpoint")
            continue
        listed = {e["path"]: e for e in checkpoint.entries(name)}
        base = checkpoint.path / "folders" / name
        for relative, entry in listed.items():
            target = base.joinpath(*relative.split("/"))
            try:
                size = target.stat().st_size
            except OSError:
                problems.append(f"{name}/{relative}: missing")
                continue
            if size != entry["size"]:
                problems.append(f"{name}/{relative}: size {size}, expected {entry['size']}")
            elif not quick and hash_file(target) != entry["sha256"]:
                problems.append(f"{name}/{relative}: content changed (SHA-256 differs)")
        if base.is_dir():
            for current, _, files in os.walk(base):
                for file in files:
                    relative = Path(current, file).relative_to(base).as_posix()
                    if relative not in listed:
                        problems.append(f"{name}/{relative}: not listed in checkpoint.json")
    return problems


# --- the backup gate (D39) ---------------------------------------------------


@dataclass(frozen=True)
class FolderProtection:
    """One folder's backup state."""

    name: str
    checkpoint: str | None  # the checkpoint folder's name
    created: str | None
    reliable: bool
    current: bool | None  # None when the live folder could not be read
    detail: str

    def as_json(self) -> dict[str, Any]:
        """For --json."""
        return {
            "folder": self.name,
            "checkpoint": self.checkpoint,
            "created": self.created,
            "reliable": self.reliable,
            "current": self.current,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class Protection:
    """The backup gate for a project: every declared folder's state."""

    folders: tuple[FolderProtection, ...]
    directory: Path

    @property
    def protected(self) -> bool:
        """A reliable checkpoint covers every folder."""
        return bool(self.folders) and all(f.reliable for f in self.folders)

    @property
    def current(self) -> bool:
        """Protected, and the live files still match."""
        return self.protected and all(f.current for f in self.folders)

    def line(self) -> str:
        """One line for `sk8r status`."""
        if not self.folders:
            return "no folders declared"
        if not self.protected:
            missing = ", ".join(f.name for f in self.folders if not f.reliable)
            return f"none for {missing}: run sk8r checkpoint save <label>"
        newest = max(f.created or "" for f in self.folders)
        oldest = min(f.created or "" for f in self.folders)
        when = newest if newest == oldest else f"{oldest} to {newest}"
        if self.current:
            return f"protected ({when}); current state saved"
        changed = ", ".join(f.name for f in self.folders if not f.current)
        return f"protected ({when}); changed since: {changed}; run sk8r checkpoint save <label>"

    def as_json(self) -> dict[str, Any]:
        """For --json."""
        return {
            "protected": self.protected,
            "current": self.current,
            "directory": str(self.directory),
            "folders": [f.as_json() for f in self.folders],
        }


def _compare(live: Scan, entries: list[dict[str, Any]]) -> str | None:
    recorded = {e["path"]: (e["size"], e["mtime_ns"]) for e in entries}
    added = [p for p in live.files if p not in recorded]
    removed = [p for p in recorded if p not in live.files]
    changed = [p for p in live.files if p in recorded and live.files[p] != recorded[p]]
    if not (added or removed or changed):
        return None
    parts = [f"{len(v)} {k}" for k, v in (("changed", changed), ("new", added), ("removed", removed)) if v]
    example = (changed or added or removed)[0]
    return ", ".join(parts) + f" (for example {example})"


def protection(
    root: Path,
    config: Config,
    *,
    quick: bool = False,
    only: tuple[str, ...] | None = None,
    user: dict[str, Any] | None = None,
) -> Protection:
    """Each declared folder's newest complete checkpoint that still verifies, and whether it is current.

    ``quick`` checks the checkpoint's sizes only (status and doctor); the guard hashes every file.
    A reliable checkpoint the live files match wins over a newer one they do not: after a switch the
    newest is the safety checkpoint of the state before it.
    """
    from sk8r.defaults import load

    user = load() if user is None else user
    directory = checkpoints_dir(root, config, user)
    checkpoints, _ = list_checkpoints(directory)
    resolved = {r.spec.name: r for r in resolve_folders(root, config, user)}
    results = []
    for name in only or tuple(config.folders):
        if name not in resolved:
            raise CheckpointError(f"no folder {name!r} in sk8r.toml")
        folder = resolved[name]
        chosen: Checkpoint | None = None
        failed: list[str] = []
        live = scan(folder.path, folder.spec) if folder.problem is None and folder.path is not None else None
        difference: str | None = None
        for checkpoint in checkpoints:
            info = checkpoint.data["folders"].get(name)
            if info is None or info["status"] != "complete":
                continue
            unlike = _compare(live, checkpoint.entries(name)) if live is not None else None
            if chosen is not None and (live is None or unlike is not None):
                continue  # already protected; only a match with the live files is better
            problems = verify(checkpoint, quick=quick, folders=(name,))
            if not problems:
                chosen, difference = checkpoint, unlike
                if unlike is None:
                    break
                continue
            failed.append(f"{checkpoint.path.name}: {problems[0]}")
        if chosen is None:
            detail = "no reliable checkpoint" + (f" ({'; '.join(failed[:2])})" if failed else "")
            results.append(FolderProtection(name, None, None, False, None, detail))
            continue
        if live is None:
            current, detail = None, f"live folder unreadable: {folder.problem}"
        else:
            current = difference is None
            detail = "current state saved" if current else f"changed since: {difference}"
        results.append(FolderProtection(name, chosen.path.name, chosen.created, True, current, detail))
    return Protection(tuple(results), directory)


# --- saving ------------------------------------------------------------------


@dataclass(frozen=True)
class SavePlan:
    """What a save will copy, measured before anything is copied."""

    label: str
    note: str
    kind: str
    directory: Path
    folders: tuple[tuple[Resolved, Scan], ...]

    @property
    def size(self) -> int:
        """Bytes covered."""
        return sum(found.size for _, found in self.folders)


def human(size: int) -> str:
    """A size for people, in decimal units."""
    for unit, factor in (("GB", 10**9), ("MB", 10**6), ("KB", 10**3)):
        if size >= factor:
            return f"{size / factor:.1f} {unit}"
    return f"{size} bytes"


def plan_save(
    root: Path,
    config: Config,
    label: str,
    *,
    note: str = "",
    kind: str = "user",
    only: tuple[str, ...] | None = None,
    allow_empty: bool = False,
    user: dict[str, Any] | None = None,
) -> SavePlan:
    """Resolve and measure the folders; refuse before copying anything if one cannot be taken whole.

    ``allow_empty`` is for safety checkpoints: an emptied folder is a state a switch may start from.
    """
    from sk8r.defaults import load

    if not _LABEL.match(label):
        raise CheckpointError(f"label {label!r}: use letters, digits, '.', '_' and '-' (at most 64)")
    if not config.folders:
        raise CheckpointError("sk8r.toml declares no [folders.<name>]; declare the folders to checkpoint first")
    user = load() if user is None else user
    directory = checkpoints_dir(root, config, user)
    names = only or tuple(config.folders)
    unknown = [n for n in names if n not in config.folders]
    if unknown:
        raise CheckpointError(f"no folder {unknown[0]!r} in sk8r.toml; declared: {', '.join(config.folders)}")
    chosen = [r for r in resolve_folders(root, config, user) if r.spec.name in names]
    problems = [f"{r.spec.name}: {r.problem}" for r in chosen if r.problem]
    measured = []
    for folder in chosen:
        if folder.problem or folder.path is None:
            continue
        found = scan(folder.path, folder.spec)
        if found.size > folder.spec.max_size:
            problems.append(
                f"{folder.spec.name}: {human(found.size)} is over its max_size of {human(folder.spec.max_size)}; "
                "narrow include/exclude or raise max_size"
            )
        if not found.files and not allow_empty:
            problems.append(f"{folder.spec.name}: its patterns cover no files in {folder.path}")
        measured.append((folder, found))
    if problems:
        raise CheckpointError("cannot take every folder whole; nothing copied:\n  " + "\n  ".join(problems))
    return SavePlan(label, note, kind, directory, tuple(measured))


def describe_save(plan: SavePlan) -> list[str]:
    """The numbered plan shown before a save."""
    lines = [f"Checkpoint {plan.label!r} into {plan.directory}:"]
    for number, (folder, found) in enumerate(plan.folders, 1):
        extra = f"; {len(found.links)} link(s) recorded, not followed" if found.links else ""
        lines.append(
            f"{number}. {folder.spec.name}: {len(found.files)} files, {human(found.size)} from {folder.path} "
            f"(from {folder.source}){extra}"
        )
    lines.append(
        f"Total {human(plan.size)}. Each file is hashed as it is read and again after it is written; "
        "a locked or changing file makes the checkpoint incomplete, not reliable."
    )
    return lines


def save(plan: SavePlan, project: str, now: datetime | None = None) -> Checkpoint:
    """Copy, check and record; written as ``<name>.partial`` and renamed when finished."""
    now = now or datetime.now(UTC)
    name = f"{now.strftime(_STAMP)}-{plan.label}"
    final = plan.directory / name
    partial = plan.directory / f"{name}.partial"
    if final.exists() or partial.exists():
        raise CheckpointError(f"{final} already exists; choose another label or wait a second")
    partial.mkdir(parents=True)
    entries: list[dict[str, Any]] = []
    folders: dict[str, Any] = {}
    for folder, found in plan.folders:
        assert folder.path is not None  # plan_save keeps only resolved folders
        problems = [f"{p}: could not be read" for p in found.unreadable]
        count = size = 0
        for relative in sorted(found.files):
            source = folder.path.joinpath(*relative.split("/"))
            target = partial / "folders" / folder.spec.name / Path(*relative.split("/"))
            try:
                sha, length, mtime = copy_verified(source, target)
            except PermissionError:
                problems.append(f"{relative}: could not be read (locked by a running program?)")
                target.unlink(missing_ok=True)
                continue
            except (OSError, CheckpointError) as exc:
                problems.append(f"{relative}: {exc}")
                target.unlink(missing_ok=True)
                continue
            entries.append(
                {"folder": folder.spec.name, "path": relative, "size": length, "mtime_ns": mtime, "sha256": sha}
            )
            count += 1
            size += length
        folders[folder.spec.name] = {
            "declared": folder.spec.declared(),
            "location": str(folder.path),
            "from": folder.source,
            "include": list(folder.spec.include),
            "exclude": list(folder.spec.exclude),
            "status": "incomplete" if problems else "complete",
            "problems": problems,
            "files": count,
            "bytes": size,
            "links": found.links,
        }
    data = {
        "checkpoint_version": CHECKPOINT_VERSION,
        "project": project,
        "label": plan.label,
        "note": plan.note,
        "kind": plan.kind,
        "created": now.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),  # microseconds order same-second saves
        "sk8r": __version__,
        "folders": folders,
        "entries": entries,
    }
    (partial / "checkpoint.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (partial / "README.md").write_text(_readme(data), encoding="utf-8")
    partial.rename(final)
    return Checkpoint(final, data)


def _readme(data: dict[str, Any]) -> str:
    lines = [
        f"# sk8r checkpoint: {data['label']}",
        "",
        f"Project {data['project']}, made {data['created']} by sk8r {data['sk8r']}."
        + (f" Note: {data['note']}" if data["note"] else ""),
        "",
        "Private: these are copies of your own files and may hold account details. Do not share them.",
        "",
        "| Folder | Status | Files | Copied from |",
        "| --- | --- | ---: | --- |",
    ]
    lines += [
        f"| {name} | {info['status']} | {info['files']} | {info['location']} |"
        for name, info in data["folders"].items()
    ]
    lines += [
        "",
        "`folders/<name>/` holds each folder's files at their own relative paths; `checkpoint.json` lists",
        "every file's size, modification time and SHA-256. Check it with `sk8r checkpoint verify`.",
        "To restore without `sk8r checkpoint switch`, close the programs that use the folder and back up what is there now.",
        "Ask your AI to show which files it would copy back from `folders/<name>/` and approve the plan before it copies them.",
        "",
        "If neither sk8r nor an AI is available, close the programs that use the folder and back up what is there now.",
        "Copy the files from `folders/<name>/` back into the folder they came from.",
        "",
    ]
    return "\n".join(lines)


# --- the command ----------------------------------------------------------------


def confirm(args: argparse.Namespace, question: str) -> bool:
    """``--yes``, or a yes typed at a terminal."""
    if args.yes:
        return True
    try:
        return sys.stdin.isatty() and input(question).strip().lower() in ("y", "yes")
    except EOFError:
        return False


def command(args: argparse.Namespace) -> int:
    """``sk8r checkpoint save|list|verify|guard|switch``."""
    if args.checkpoint_action == "switch":
        from sk8r.switch import command as switch_command

        return switch_command(args)
    root = find_root(args.project or Path.cwd())
    config = load_config(root)
    only = tuple(args.folder) if getattr(args, "folder", None) else None
    if args.checkpoint_action == "save":
        plan = plan_save(root, config, args.label, note=args.note or "", only=only)
        lines = describe_save(plan)
        if args.json and args.dry_run:
            print(json.dumps({"checkpoint_version": 1, "plan": lines}))
            return 0
        print("\n".join(lines), file=sys.stderr if args.json else sys.stdout)
        if args.dry_run:
            return 0
        if not confirm(args, "Make this checkpoint? [y/N] "):
            print("sk8r: confirmation required; review the plan and use --yes.", file=sys.stderr)
            return 1
        made = save(plan, config.project.name)
        problems = verify(made) if made.complete else []
        reliable = made.complete and not problems
        if args.json:
            print(json.dumps({"checkpoint_version": 1, "path": str(made.path), "reliable": reliable, **made.data}))
        else:
            print(f"Saved {made.path}")
            for name, info in made.data["folders"].items():
                print(f"  {name}: {info['status']}, {info['files']} files, {human(info['bytes'])}")
                for problem in info["problems"][:10]:
                    print(f"    {problem}")
            print(
                "Reliable: every file copied and checked."
                if reliable
                else "NOT reliable: close the programs using these files and save again."
            )
        return 0 if reliable else 1
    directory = checkpoints_dir(root, config)
    if args.checkpoint_action == "list":
        checkpoints, problems = list_checkpoints(directory)
        rows = []
        for checkpoint in checkpoints:
            bad = verify(checkpoint, quick=True) if checkpoint.complete else ["incomplete"]
            size = sum(int(info["bytes"]) for info in checkpoint.data["folders"].values())
            rows.append(
                {
                    "name": checkpoint.path.name,
                    "label": checkpoint.label,
                    "kind": checkpoint.data["kind"],
                    "created": checkpoint.created,
                    "note": checkpoint.data["note"],
                    "folders": list(checkpoint.data["folders"]),
                    "bytes": size,
                    "reliable": not bad,
                }
            )
        if args.json:
            print(json.dumps({"checkpoint_version": 1, "directory": str(directory), "checkpoints": rows}))
        else:
            print(f"Checkpoints in {directory}:")
            for row in rows:
                state = "reliable (sizes)" if row["reliable"] else "NOT reliable"
                note = f" - {row['note']}" if row["note"] else ""
                print(
                    f"  {row['name']}  {row['kind']}  {', '.join(row['folders'])}  {human(row['bytes'])}  {state}{note}"
                )
            if not rows:
                print("  none")
            for problem in problems:
                print(f"  {problem}")
        return 0
    if args.checkpoint_action == "verify":
        checkpoint = find(directory, None if args.latest else args.label)
        problems = (
            ["incomplete when saved: " + n for n, i in checkpoint.data["folders"].items() if i["status"] != "complete"]
        ) + verify(checkpoint, quick=args.quick)
        if args.json:
            print(
                json.dumps(
                    {
                        "checkpoint_version": 1,
                        "path": str(checkpoint.path),
                        "reliable": not problems,
                        "problems": problems,
                    }
                )
            )
        else:
            print(
                f"{checkpoint.path}: "
                + ("reliable" + (" (sizes only)" if args.quick else "") if not problems else "NOT reliable")
            )
            for problem in problems[:20]:
                print(f"  {problem}")
        return 0 if not problems else 1
    # guard
    state = protection(root, config, quick=args.quick, only=only)
    if args.json:
        print(json.dumps({"checkpoint_version": 1, **state.as_json()}))
    else:
        print("Protection: " + state.line())
        for folder in state.folders:
            print(f"  {folder.name}: {folder.checkpoint or '-'}: {folder.detail}")
        if not state.current:
            print("Do not change these folders until sk8r checkpoint guard passes.")
    return 0 if state.current else 1


def status_protection(project: Path) -> dict[str, Any] | None:
    """The backup gate for `sk8r status` (sizes only), or ``None`` without declared folders."""
    try:
        root = find_root(project)
        if not (root / "sk8r.toml").is_file():
            return None
        config = load_config(root)
        if not config.folders:
            return None
        state = protection(root, config, quick=True)
    except (CheckpointError, ValueError, OSError) as exc:
        return {"protected": False, "current": False, "line": f"unknown: {exc}", "folders": []}
    return {**state.as_json(), "line": state.line()}
