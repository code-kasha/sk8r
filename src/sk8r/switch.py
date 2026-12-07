"""Switching declared folders to a checkpoint (DESIGN "Phase 8", Step 8.4; D39, D44).

``sk8r checkpoint switch`` is the one command that replaces files in a declared folder, so it
never does so before a *safety* checkpoint of the current state exists and has been verified in
full. Each file is written beside its target, hashed, and moved into place with one replace;
removals come last. Any failure, Ctrl+C included, puts back what was touched from the safety
checkpoint. Only files that both the folder's current patterns and the checkpoint's own patterns
cover are ever removed: a file the checkpoint never looked at is not "missing" from it.

Files are replaced, never written into, so the other name of a hard-linked file keeps its content.
The link itself is lost, though, and switching back does not rejoin the two names. Mod managers that
deploy with hard links depend on them, so such files are refused unless ``--allow-hard-links``.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sk8r.checkpoint import (
    Checkpoint,
    CheckpointError,
    Resolved,
    SavePlan,
    checkpoints_dir,
    confirm,
    copy_verified,
    find,
    hash_file,
    human,
    is_link,
    plan_save,
    protection,
    save,
    scan,
    verify,
)
from sk8r.config import Config, load_config
from sk8r.git import find_root
from sk8r.patterns import matches_any


@dataclass
class FolderChanges:
    """What a switch does to one folder; paths are relative, with forward slashes."""

    folder: Resolved
    path: Path
    target: dict[str, dict[str, Any]]  # the checkpoint's entries by path
    live: dict[str, tuple[int, int]]  # covered live files: (size, mtime_ns)
    added: list[str] = field(default_factory=list)
    overwritten: dict[str, str] = field(default_factory=dict)  # target path -> live path (letter case may differ)
    removed: list[str] = field(default_factory=list)
    linked: list[str] = field(default_factory=list)  # live files to replace or remove that have other hard links
    unchanged: int = 0
    ignored: int = 0  # covered now, but outside the checkpoint's own patterns: left alone

    @property
    def name(self) -> str:
        """The folder's name in sk8r.toml."""
        return self.folder.spec.name

    @property
    def any(self) -> bool:
        """Whether anything changes."""
        return bool(self.added or self.overwritten or self.removed)

    def as_json(self) -> dict[str, Any]:
        """For --json."""
        return {
            "folder": self.name,
            "location": str(self.path),
            "added": sorted(self.added),
            "overwritten": sorted(self.overwritten),
            "removed": sorted(self.removed),
            "hard_linked": sorted(self.linked),
            "unchanged": self.unchanged,
            "ignored": self.ignored,
        }


@dataclass(frozen=True)
class SwitchPlan:
    """A verified target, the changes it needs, and the safety checkpoint to make first."""

    target: Checkpoint
    changes: tuple[FolderChanges, ...]
    safety: SavePlan
    kept: tuple[str, ...]  # declared folders this switch does not touch
    allow_hard_links: bool = False

    @property
    def any(self) -> bool:
        """Whether anything changes."""
        return any(c.any for c in self.changes)

    @property
    def links_problem(self) -> str | None:
        """Why hard-linked files stop this switch, unless they were allowed."""
        linked = [f"{c.name}/{p}" for c in self.changes for p in sorted(c.linked)]
        if not linked or self.allow_hard_links:
            return None
        return (
            f"{len(linked)} file(s) to replace or remove are hard-linked (for example {linked[0]}). "
            "Some programs keep one file under two names. Switching would break those links for good; "
            "use the program that made them, choose other "
            "folders with --folder, or accept it with --allow-hard-links."
        )


@dataclass
class SwitchResult:
    """What happened. ``state`` is ``switched``, ``unchanged``, ``stopped``, ``restored`` or ``failed``."""

    state: str
    safety: Checkpoint | None = None
    problems: list[str] = field(default_factory=list)
    restore_problems: list[str] = field(default_factory=list)


def _at(base: Path, relative: str) -> Path:
    return base.joinpath(*relative.split("/"))


def _safe_relative(relative: object) -> bool:
    """Whether a path from ``checkpoint.json`` stays inside its folder on this platform."""
    if not isinstance(relative, str) or "\0" in relative:
        return False
    if os.name == "nt" and ("\\" in relative or ":" in relative):
        return False
    return all(part not in ("", ".", "..") for part in relative.split("/"))


def _in_the_way(base: Path, relative: str) -> str | None:
    """Why ``relative`` cannot be added: a link or a file among its parents, or something there already."""
    current = base
    parts = relative.split("/")
    for part in parts[:-1]:
        current = current / part
        if not os.path.lexists(current):
            return None
        if is_link(current):
            return f"{relative}: its folder {current} is a link, which sk8r never follows"
        if not current.is_dir():
            return f"{relative}: {current} is a file where a folder is needed"
    if os.path.lexists(current / parts[-1]):
        return f"{relative}: something that cannot be backed up is already there"
    return None


def _same_file(base: Path, one: str, other: str) -> bool:
    try:
        return os.path.samefile(_at(base, one), _at(base, other))
    except OSError:
        return False


def _hard_linked(changes: FolderChanges) -> list[str]:
    """The live files to replace or remove that have another name elsewhere on the drive."""
    # lstat, not the folder scan: Windows directory listings do not carry the link count.
    return [p for p in (*changes.overwritten.values(), *changes.removed) if _at(changes.path, p).lstat().st_nlink > 1]


def _changes(folder: Resolved, checkpoint: Checkpoint) -> tuple[FolderChanges, list[str]]:
    """Compare a live folder with the checkpoint, and say why it cannot be switched (if so)."""
    spec = folder.spec
    if folder.problem or folder.path is None:
        raise CheckpointError(f"{spec.name}: {folder.problem}")
    base = folder.path
    info = checkpoint.data["folders"][spec.name]
    target = {str(e["path"]): e for e in checkpoint.entries(spec.name)}
    found = scan(base, spec)
    problems = [f"{spec.name}/{p}: could not be read" for p in found.unreadable]
    result = FolderChanges(folder, base, target, found.files)
    uncovered = [p for p in target if not matches_any(spec.include, p) or matches_any(spec.exclude, p)]
    if uncovered:
        problems.append(
            f"{spec.name}: the checkpoint holds {len(uncovered)} file(s) the patterns in sk8r.toml no longer cover "
            f"(for example {uncovered[0]}), so the current ones could not be backed up; widen include/exclude first"
        )
        return result, problems
    extra = []
    for path in found.files:
        if path in target:
            continue
        if matches_any(info["include"], path) and not matches_any(info["exclude"], path):
            extra.append(path)
        else:
            result.ignored += 1
    by_case = {path.casefold(): path for path in extra}
    for path, entry in target.items():
        if path in found.files:
            try:
                same = (
                    found.files[path] == (entry["size"], entry["mtime_ns"])
                    and hash_file(_at(base, path)) == entry["sha256"]
                )
            except OSError:
                problems.append(f"{spec.name}/{path}: could not be read (locked by a running program?)")
                continue
            if same:
                result.unchanged += 1
            else:
                result.overwritten[path] = path
            continue
        # On a file system that ignores letter case, "Mod.txt" and "mod.txt" are one file.
        alias = by_case.get(path.casefold())
        if alias is not None and alias in extra and _same_file(base, path, alias):
            result.overwritten[path] = alias
            extra.remove(alias)
            continue
        blocked = _in_the_way(base, path)
        if blocked:
            problems.append(f"{spec.name}/{blocked}")
        else:
            result.added.append(path)
    result.removed = extra
    result.linked = _hard_linked(result)
    return result, problems


def _space_problem(changes: FolderChanges) -> str | None:
    """Whether the live drive lacks room for the growth plus the largest temporary file."""
    sizes = [int(changes.target[p]["size"]) for p in (*changes.added, *changes.overwritten)]
    growth = sum(sizes) - sum(changes.live[p][0] for p in changes.overwritten.values())
    needed = max(growth, 0) + max(sizes, default=0)
    free = shutil.disk_usage(changes.path).free
    return f"{changes.name}: needs {human(needed)} free, {human(free)} available" if free < needed else None


def plan_switch(
    root: Path,
    config: Config,
    label: str,
    *,
    only: tuple[str, ...] | None = None,
    allow_hard_links: bool = False,
) -> SwitchPlan:
    """Check the gate and the target, and work out every change. Writes nothing.

    Hard-linked files do not stop the plan, so it can show them; ``apply_switch`` refuses them.
    """
    if not config.folders:
        raise CheckpointError("sk8r.toml declares no [folders.<name>]; there is nothing to switch")
    unknown = [n for n in only or () if n not in config.folders]
    if unknown:
        raise CheckpointError(f"no folder {unknown[0]!r} in sk8r.toml; declared: {', '.join(config.folders)}")
    gate = protection(root, config)
    if not gate.protected:
        raise CheckpointError(f"not protected, so nothing may be replaced: {gate.line()}")
    target = find(checkpoints_dir(root, config), label)
    if target.data["project"] != config.project.name:
        raise CheckpointError(f"{target.path.name} belongs to project {target.data['project']!r}")
    held = target.data["folders"]
    names = tuple(dict.fromkeys(only or held))
    for name in names:
        if name not in held:
            raise CheckpointError(f"{target.path.name} does not hold folder {name!r}; it holds: {', '.join(held)}")
        if name not in config.folders:
            raise CheckpointError(f"{target.path.name} holds {name!r}, not declared in sk8r.toml; choose with --folder")
        if held[name]["status"] != "complete":
            raise CheckpointError(f"{target.path.name}: {name} is incomplete, so it cannot be switched to")
        unsafe = [e["path"] for e in target.entries(name) if not _safe_relative(e["path"])]
        if unsafe:
            raise CheckpointError(f"{target.path.name}: unsafe path {unsafe[0]!r} in checkpoint.json")
    damaged = verify(target, folders=names)
    if damaged:
        raise CheckpointError(f"{target.path.name} does not verify; nothing changed:\n  " + "\n  ".join(damaged[:10]))
    safety = plan_save(
        root,
        config,
        "before-undo" if target.data["kind"] == "safety" else f"before-{target.label}"[:64],
        note=f"Automatic, before switching to {target.path.name}",
        kind="safety",
        only=names,
        allow_empty=True,
    )
    changes = []
    problems = []
    for folder, _ in safety.folders:
        change, found = _changes(folder, target)
        changes.append(change)
        problems += found
        space = None if found else _space_problem(change)
        problems += [space] if space else []
    if problems:
        raise CheckpointError("cannot switch; nothing changed:\n  " + "\n  ".join(problems[:20]))
    kept = tuple(n for n in config.folders if n not in names)
    return SwitchPlan(target, tuple(changes), safety, kept, allow_hard_links)


def describe_switch(plan: SwitchPlan) -> list[str]:
    """The plan shown before the one confirmation."""
    target = plan.target
    note = f" ({target.data['note']})" if target.data["note"] else ""
    lines = [f"Switch to {target.path.name}{note}; every file in it was checked."]
    if not plan.any:
        return [*lines, "The folders already match it; nothing to do."]
    lines.append(
        f"1. Back up the current state first: {plan.safety.label!r} (safety), {human(plan.safety.size)}, "
        f"into {plan.safety.directory}. If it cannot be verified, nothing else happens."
    )
    for number, c in enumerate(plan.changes, 2):
        lines.append(f"{number}. {c.name} in {c.path}: {c.unchanged} unchanged")
        for word, paths, size in (
            ("add", c.added, sum(int(c.target[p]["size"]) for p in c.added)),
            ("overwrite", list(c.overwritten), sum(int(c.target[p]["size"]) for p in c.overwritten)),
            ("remove", c.removed, sum(c.live[p][0] for p in c.removed)),
        ):
            if paths:
                shown = ", ".join(sorted(paths)[:3]) + (", ..." if len(paths) > 3 else "")
                lines.append(f"   {word} {len(paths)} ({human(size)}): {shown}")
        if c.linked:
            lines.append(f"   {len(c.linked)} of these are hard-linked; their links would be lost for good")
        if c.ignored:
            lines.append(f"   leave {c.ignored} file(s) the checkpoint's own patterns did not cover")
        links = target.data["folders"][c.name]["links"]
        if links:
            lines.append(f"   {len(links)} link(s) were recorded, not copied; they are not recreated")
    if plan.kept:
        lines.append(f"Not touched: {', '.join(plan.kept)}")
    lines.append("Close the programs that use these folders. If anything fails, sk8r puts the current state back.")
    return lines


# --- applying ----------------------------------------------------------------


def lock_problem(path: Path) -> str | None:
    """Why a live file cannot be replaced now: in use or read-only. Changes nothing.

    Windows: open it as a replace would need (write and delete) and share it with nobody, which
    fails while any program has it open. Elsewhere programs do not lock files this way, so only
    permissions are checked.
    """
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel32.CreateFileW
        create.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        create.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        read_write_delete = 0xC0000000 | 0x00010000
        open_existing, open_reparse_point = 3, 0x00200000
        handle = create(str(path), read_write_delete, 0, None, open_existing, open_reparse_point, None)
        if handle == wintypes.HANDLE(-1).value:
            return ctypes.FormatError(ctypes.get_last_error()).strip()
        kernel32.CloseHandle(handle)
        return None
    try:
        with path.open("r+b"):
            pass
    except OSError as exc:
        return exc.strerror or str(exc)
    return None if os.access(path.parent, os.W_OK) else "its folder is not writable"


def _place(source: Path, base: Path, relative: str, entry: dict[str, Any], live: str | None, mode: int | None) -> None:
    """Put one checkpoint file at ``relative``: a checked temporary file beside it, then one replace.

    ``live`` is the existing file to replace, which may differ from ``relative`` in letter case.
    """
    final = _at(base, relative)
    final.parent.mkdir(parents=True, exist_ok=True)
    temporary = final.parent / f".sk8r-{secrets.token_hex(4)}.tmp"
    try:
        sha, _, _ = copy_verified(source, temporary)
        if sha != entry["sha256"]:
            raise CheckpointError("the checkpoint's copy changed")
        os.utime(temporary, ns=(entry["mtime_ns"], entry["mtime_ns"]))
        if mode is not None and os.name != "nt":
            temporary.chmod(mode)
        os.replace(temporary, final if live is None else _at(base, live))
        if live is not None and live != relative:
            os.rename(_at(base, live), final)
    finally:
        temporary.unlink(missing_ok=True)


def _prune(base: Path, path: Path) -> None:
    """Remove the folders above ``path`` that are now empty, never the declared folder itself."""
    for parent in path.parents:
        if parent == base:
            break
        try:
            parent.rmdir()
        except FileNotFoundError:
            continue
        except OSError:
            break


def _remove(base: Path, relative: str) -> None:
    path = _at(base, relative)
    path.unlink(missing_ok=True)
    _prune(base, path)


@dataclass
class _Touched:
    """One change begun in a live folder, with enough to undo it."""

    changes: FolderChanges
    target: str | None  # the path written, if any
    live: str | None  # the path that was there before, if any
    mode: int | None = None


def _before(changes: FolderChanges, relative: str, saved: dict[str, dict[str, Any]]) -> int:
    """The live file's mode, after checking it is still the one in the safety checkpoint."""
    info = _at(changes.path, relative).lstat()
    entry = saved[relative]
    if not stat.S_ISREG(info.st_mode) or (info.st_size, info.st_mtime_ns) != (entry["size"], entry["mtime_ns"]):
        raise CheckpointError(f"{changes.name}/{relative}: changed after it was backed up")
    return stat.S_IMODE(info.st_mode)


def _replace(plan: SwitchPlan, safety: Checkpoint, touched: list[_Touched]) -> None:
    """Write every added and overwritten file, then remove. Records each change before making it."""
    saved = {c.name: {e["path"]: e for e in safety.entries(c.name)} for c in plan.changes}
    for c in plan.changes:
        source = plan.target.path / "folders" / c.name
        for relative in sorted(c.added):
            blocked = _in_the_way(c.path, relative)
            if blocked:
                raise CheckpointError(f"{c.name}/{blocked}")
            touched.append(_Touched(c, relative, None))
            _place(_at(source, relative), c.path, relative, c.target[relative], None, None)
        for relative, live in sorted(c.overwritten.items()):
            mode = _before(c, live, saved[c.name])
            touched.append(_Touched(c, relative, live, mode))
            _place(_at(source, relative), c.path, relative, c.target[relative], live, mode)
    for c in plan.changes:
        for relative in sorted(c.removed):
            mode = _before(c, relative, saved[c.name])
            touched.append(_Touched(c, None, relative, mode))
            _remove(c.path, relative)


def _mismatches(plan: SwitchPlan, checkpoint: Checkpoint) -> list[str]:
    """How the live folders differ from ``checkpoint``, hashing every file its patterns cover."""
    problems = []
    for c in plan.changes:
        info = checkpoint.data["folders"][c.name]
        expected = {e["path"]: e for e in checkpoint.entries(c.name)}
        for relative, entry in expected.items():
            path = _at(c.path, relative)
            try:
                if is_link(path) or hash_file(path) != entry["sha256"]:
                    problems.append(f"{c.name}/{relative}: content differs")
            except OSError as exc:
                problems.append(f"{c.name}/{relative}: {exc.strerror or exc}")
        by_case = {p.casefold(): p for p in expected}
        found = scan(c.path, c.folder.spec)
        problems += [f"{c.name}/{p}: could not be read" for p in found.unreadable]
        for relative in found.files:
            if relative in expected or not matches_any(info["include"], relative):
                continue
            if matches_any(info["exclude"], relative):
                continue
            alias = by_case.get(relative.casefold())
            if alias is None or not _same_file(c.path, relative, alias):
                problems.append(f"{c.name}/{relative}: should not be there")
    return problems


def _undo(item: _Touched, safety: Checkpoint, entry: dict[str, Any] | None) -> None:
    base = item.changes.path
    if entry is None:  # an added file
        assert item.target is not None  # every change writes, removes or both
        _remove(base, item.target)
        return
    live = str(entry["path"])
    present = _at(base, live)
    if item.target in (None, live) and present.is_file() and hash_file(present) == entry["sha256"]:
        if present.stat().st_mtime_ns != entry["mtime_ns"]:
            os.utime(present, ns=(entry["mtime_ns"], entry["mtime_ns"]))
        return
    current = next((p for p in (item.target, live) if p and os.path.lexists(_at(base, p))), None)
    source = _at(safety.path / "folders" / item.changes.name, live)
    _place(source, base, live, entry, current, item.mode)


def _restore(plan: SwitchPlan, safety: Checkpoint, touched: list[_Touched]) -> list[str]:
    """Undo only what was touched, newest first, carrying on past failures; then check every file."""
    saved = {c.name: {e["path"]: e for e in safety.entries(c.name)} for c in plan.changes}
    failed = []
    for item in reversed(touched):
        name = item.changes.name
        try:
            _undo(item, safety, saved[name][item.live] if item.live is not None else None)
        except (OSError, CheckpointError) as exc:
            failed.append(f"{name}/{item.live or item.target}: {exc}")
    return failed + _mismatches(plan, safety)


def apply_switch(plan: SwitchPlan, project: str) -> SwitchResult:
    """Back up, check locks, replace, check; on any failure put the current state back."""
    if not plan.any:
        return SwitchResult("unchanged")
    if plan.links_problem:
        return SwitchResult("stopped", None, [plan.links_problem])
    safety = save(plan.safety, project)
    result = SwitchResult("stopped", safety)
    for name, info in safety.data["folders"].items():
        result.problems += [f"{name}/{p}" for p in info["problems"]]
    result.problems += verify(safety)
    if result.problems:
        return result
    for c in plan.changes:
        saved = {e["path"]: (e["size"], e["mtime_ns"]) for e in safety.entries(c.name)}
        if saved != c.live or scan(c.path, c.folder.spec).files != c.live:
            result.problems.append(f"{c.name}: changed since the plan was shown; close its programs and try again")
            continue
        if not plan.allow_hard_links:
            result.problems += [f"{c.name}/{p}: hard-linked since the plan was shown" for p in _hard_linked(c)]
        for relative in sorted([*c.overwritten.values(), *c.removed]):
            problem = lock_problem(_at(c.path, relative))
            if problem:
                result.problems.append(f"{c.name}/{relative}: {problem}")
    if result.problems:
        return result
    print(f"Current state saved and checked: {safety.path}", file=sys.stderr, flush=True)
    touched: list[_Touched] = []
    try:
        _replace(plan, safety, touched)
        result.problems = _mismatches(plan, plan.target)
    except KeyboardInterrupt:
        result.problems = ["interrupted"]
    except Exception as exc:  # noqa: BLE001 - whatever went wrong, the live folders must be put back
        result.problems = [str(exc) or type(exc).__name__]
    if not result.problems:
        result.state = "switched"
        return result
    print("The switch failed; putting the current state back.", file=sys.stderr, flush=True)
    result.restore_problems = _restore(plan, safety, touched)
    result.state = "failed" if result.restore_problems else "restored"
    return result


# --- the command -------------------------------------------------------------


def command(args: argparse.Namespace) -> int:
    """``sk8r checkpoint switch``: exit 0 only when the folders match the checkpoint."""
    root = find_root(args.project or Path.cwd())
    config = load_config(root)
    only = tuple(args.folder) if args.folder else None
    plan = plan_switch(root, config, args.label, only=only, allow_hard_links=args.allow_hard_links)
    lines = describe_switch(plan)
    data: dict[str, Any] = {
        "checkpoint_version": 1,
        "target": plan.target.path.name,
        "folders": [c.as_json() for c in plan.changes],
    }
    if args.json and args.dry_run:
        print(json.dumps({**data, "state": "planned", "plan": lines, "blocked": plan.links_problem}))
        return 0
    print("\n".join(lines), file=sys.stderr if args.json else sys.stdout, flush=True)
    if args.dry_run:
        if plan.links_problem:
            print(f"Would stop: {plan.links_problem}")
        return 0
    if plan.any and not plan.links_problem and not confirm(args, "Switch these folders? [y/N] "):
        print("sk8r: confirmation required; review the plan and use --yes. Nothing changed.", file=sys.stderr)
        return 1
    result = apply_switch(plan, config.project.name)
    safety = result.safety.path.name if result.safety else None
    ok = result.state in ("switched", "unchanged")
    if args.json:
        data |= {"state": result.state, "safety": safety, "problems": result.problems}
        print(json.dumps({**data, "restore_problems": result.restore_problems}))
        return 0 if ok else 1
    if ok:
        if safety:
            print(f"Switched: every file matches {plan.target.path.name}.")
            print(f"To go back: sk8r checkpoint switch {safety}")
        return 0
    heading = {
        "stopped": "Stopped before any change:",
        "restored": "The switch failed. The state from before it was put back and checked. What failed:",
        "failed": "The switch failed AND the state from before it could not be fully put back. What failed:",
    }[result.state]
    print("\n".join([heading, *(f"  {p}" for p in result.problems[:20])]), file=sys.stderr)
    if result.state == "failed":
        still = ["Still different from before the switch:", *(f"  {p}" for p in result.restore_problems[:20])]
        print("\n".join(still), file=sys.stderr)
        print(
            f"The safety checkpoint holds every file from before. Close the programs using these folders, then run: "
            f"sk8r checkpoint switch {safety}",
            file=sys.stderr,
        )
    return 1
