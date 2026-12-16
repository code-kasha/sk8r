"""Choose and read the workspace view of status without writing project files."""

import stat
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from subprocess import CalledProcessError, TimeoutExpired
from time import monotonic
from tomllib import TOMLDecodeError
from typing import Literal, TypedDict

from sk8r.config import CONFIG_FILE, ConfigError
from sk8r.git import GitError, OutsideGitError, find_root, read_git, run_git
from sk8r.handoff import HandoffError, clean_line, read_handoff
from sk8r.handoff_tracking import read_records, remaining_issues
from sk8r.pulse_startup import PulseSourceError, read_pulse
from sk8r.records import RecordsBranchError, detect_records_branch
from sk8r.safewrite import SafeWriteError
from sk8r.workspace_map import WORKSPACE_MAP, Entry, read_map

_SECONDS = 5
_NAME_LENGTH = 40


class NamedProject(TypedDict):
    """The only field every project line shares."""

    name: str


class ProjectDetails(NamedProject):
    """The Pulse facts for a readable public project."""

    path: str
    items: int
    next: str | None
    handoff: str | None


class UnreadableProject(NamedProject):
    """The reason an entry could not be read."""

    path: str
    error: str


class PrivateProject(NamedProject):
    """The only public facts about a private project."""

    private: Literal[True]


ProjectLine = ProjectDetails | UnreadableProject | PrivateProject


class HandoffLine(NamedProject):
    """Progress of a public project's tracked handoff."""

    given: str
    reason: str
    total: int
    left: int | None
    settled: bool
    error: str | None


class Overview(TypedDict):
    """The JSON-ready workspace view."""

    overview_version: Literal[1]
    folder: str
    map: str | None
    projects: list[ProjectLine]
    not_in_map: list[str]
    handoffs: list[HandoffLine]
    handoffs_error: str | None


def _map_here(folder: Path) -> Path | None:
    path = folder / WORKSPACE_MAP
    try:
        path.lstat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ValueError(f"cannot read workspace map {path}: {exc}") from exc
    return path


def _nearest_map(start: Path) -> Path | None:
    return next((path for folder in (start, *start.parents) if (path := _map_here(folder)) is not None), None)


def _local_config(folder: Path) -> bool:
    path = folder / CONFIG_FILE
    return path.exists() or path.is_symlink()


def _has_config(root: Path) -> bool:
    if _local_config(root):
        return True
    try:
        records = detect_records_branch(root)
    except RecordsBranchError:
        return False
    ref = f"refs/heads/{records}"
    found = run_git(["for-each-ref", "--format=%(refname)", ref], root).splitlines()
    if ref not in found:
        return False
    try:
        return bool(read_git(root, monotonic() + _SECONDS, ["ls-tree", ref, "--", CONFIG_FILE]))
    except (CalledProcessError, TimeoutExpired, OSError) as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip() if isinstance(exc, CalledProcessError) else exc
        raise GitError(f"git ls-tree {ref} -- {CONFIG_FILE} failed: {detail}") from exc


def _outside_error(start: Path) -> GitError:
    message = f"You haven't sk8'd this project, so this doesn't make sense here.\nRun from: {start}"
    for folder in (start, *start.parents):
        if folder != start and _project_above(folder):
            return GitError(f"{message}\nNearest project: {folder}")
        if (folder / WORKSPACE_MAP).is_file():
            return GitError(f"{message}\nNearest workspace: {folder}")
    return GitError(message)


def _project_above(folder: Path) -> bool:
    if _local_config(folder):
        return True
    try:
        return (folder / ".git").exists() and find_root(folder) == folder and _has_config(folder)
    except GitError:
        return False


def _project_error(entry: Entry, name: str, reason: str) -> ProjectLine:
    if _private(entry):
        return {"name": name, "private": True}
    return {"name": name, "path": str(entry.path), "error": clean_line(reason)}


def _private(entry: Entry) -> bool:
    return isinstance(entry.note, str) and entry.note.lstrip().casefold().startswith("private:")


def _probe(root: Path, deadline: float, args: list[str]) -> tuple[bytes, bool]:
    """Read the first Git facts, and say whether this project must be trusted to be read.

    Codex's Windows sandbox runs commands as its own account, and Git refuses a repository another account owns.
    Only that refusal leads to trust, for the overview's own reads of this one project.
    """
    try:
        return read_git(root, deadline, args), False
    except CalledProcessError as exc:
        # The setting's name is in Git's message in every language.
        if sys.platform != "win32" or b"safe.directory" not in exc.stderr:
            raise
    return read_git(root, deadline, args, trust=True), True


def _read_project(entry: Entry, *, discovered: bool = False) -> ProjectLine | None:
    name = clean_line(entry.name, _NAME_LENGTH)
    deadline = monotonic() + _SECONDS
    problem = "could not read the project"
    try:
        root = entry.path.resolve()
        if not root.is_dir():
            return _project_error(entry, name, "project folder is missing")
        git_entry = root / ".git"
        if not git_entry.exists():
            if not _local_config(root):
                return None
            return _project_error(entry, name, "no Git repository at this folder")
        args = ["rev-parse", "--path-format=absolute", "--show-prefix", "--is-inside-work-tree"]
        check_worktree = discovered and git_entry.is_file()
        if check_worktree:
            args += ["--git-dir", "--git-common-dir"]
        try:
            probe, trust = _probe(root, deadline, args)
        except CalledProcessError:
            if not _local_config(root):
                return None
            raise
        prefix, inside, *git_dirs = probe.splitlines()
        if prefix or inside != b"true":
            if not _local_config(root):
                return None
            return _project_error(entry, name, "no Git repository at this folder")
        if check_worktree:
            git_dir, common_dir = git_dirs
            if git_dir != common_dir:
                return None
        found = read_pulse(root, deadline, require_plan=True, trust=trust)
        if monotonic() >= deadline:
            raise TimeoutError
        if found is None:
            return None
        if _private(entry):
            return {"name": name, "private": True}
        section = found.section
        next_line = clean_line(section.next, empty="") if section and section.next else ""
        one_offs = sum(not done for _, _, done in section.one_offs) if section else 0
        return {
            "name": name,
            "path": str(root),
            "items": 1 + len(found.expected) + one_offs,
            "next": next_line or None,
            "handoff": _handoff(root, deadline),
        }
    except (TimeoutError, TimeoutExpired):
        problem = "reading timed out"
    except PulseSourceError as exc:
        problem = str(exc)
    except (ConfigError, TOMLDecodeError, TypeError, AttributeError):
        problem = f"invalid {CONFIG_FILE}"
    except CalledProcessError:
        problem = "Git could not read the project"
    except (OSError, RuntimeError, ValueError):
        pass
    return _project_error(entry, name, problem)


def _handoff(root: Path, deadline: float) -> str | None:
    try:
        facts = read_handoff(root)
    except HandoffError:
        return None
    if facts is None or monotonic() >= deadline:
        return None
    if facts["left"]:
        return f"{facts['left']} left"
    return "read it" if not facts["total"] else None


def _children(folder: Path) -> list[Entry]:
    entries: list[Entry] = []
    for child in sorted(folder.iterdir(), key=lambda path: (path.name.casefold(), path.name)):
        if child.name == ".git":
            continue
        try:
            info = child.lstat()
        except OSError:
            continue
        junction = sys.platform == "win32" and info.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
        if stat.S_ISDIR(info.st_mode) and not junction and ((child / ".git").exists() or _local_config(child)):
            entries.append(Entry(child, child.name, "active", ""))
    return entries


def _nearby(folder: Path) -> list[Entry]:
    # A map can reference a missing or inaccessible area. The other areas still show.
    try:
        return _children(folder)
    except OSError:
        return []


def _resolved(path: Path) -> Path:
    try:
        return path.resolve()
    except (OSError, RuntimeError):
        return path


def _handoffs(folder: Path, entries: list[Entry], active: list[Entry]) -> tuple[list[HandoffLine], str | None]:
    try:
        records = read_records(folder)
    except (OSError, ValueError, SafeWriteError):
        return [], "Could not read the workspace handoff records."
    destinations = Counter(entry.path for entry in entries)
    lines: list[HandoffLine] = []
    for entry in active:
        record = records.get(entry.key)
        if record is None or _private(entry):
            continue
        left = None
        error = None
        try:
            project = entry.path.resolve()
            if project != entry.path or project == folder or not project.is_relative_to(folder):
                raise HandoffError("project path is outside the workspace or has changed")
            if destinations[project] > 1:
                raise HandoffError("project destination is listed more than once")
            left = remaining_issues(project, record)
        except HandoffError as exc:
            error = str(exc)
        except (OSError, RuntimeError):
            error = "could not resolve the project folder"
        lines.append(
            {
                "name": clean_line(entry.name, _NAME_LENGTH),
                "given": record.given.isoformat(),
                "reason": record.reason.strip(),
                "total": len(record.issues),
                "left": left,
                "settled": left == 0,
                "error": error,
            }
        )
    return lines, None


def _overview(folder: Path, map_file: Path | None) -> Overview:
    if map_file is None:
        entries = active = _children(folder)
    else:
        try:
            entries = read_map(map_file, strict=True)
        except (OSError, TypeError, ValueError) as exc:
            raise ValueError(f"cannot read workspace map {map_file}: {exc}") from exc
        entries = [replace(entry, path=_resolved(entry.path)) for entry in entries]
        private_paths = {entry.path for entry in entries if _private(entry)}
        entries = [replace(entry, note="private:") if entry.path in private_paths else entry for entry in entries]
        active = [entry for entry in entries if entry.state not in ("parked", "archived")]
    unlisted: list[str] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        reads = pool.map(_read_project, active) if map_file else pool.map(_read_discovered, active)
        shown = [(entry, line) for entry, line in zip(active, reads, strict=True) if line is not None]
        if map_file and shown:
            mapped = {entry.path for entry in entries}
            parents = sorted({entry.path.parent for entry, _ in shown})
            candidates = [entry for parent in parents for entry in _nearby(parent)]
            extra = pool.map(_read_discovered, (entry for entry in candidates if entry.path not in mapped))
            unlisted = [line["name"] for line in extra if line is not None and "items" in line]
    handoffs, handoffs_error = _handoffs(folder, entries, active) if map_file else ([], None)
    return {
        "overview_version": 1,
        "folder": str(folder),
        "map": str(map_file) if map_file else None,
        "projects": [line for _, line in shown],
        "not_in_map": unlisted,
        "handoffs": handoffs,
        "handoffs_error": handoffs_error,
    }


def _read_discovered(entry: Entry) -> ProjectLine | None:
    return _read_project(entry, discovered=True)


def workspace_status(start: Path) -> Overview | None:
    """Return the overview, None for ordinary project status, or raise a status error."""
    try:
        root = find_root(start)
    except OutsideGitError:
        root = None
    start = start.resolve()
    if root is not None and _has_config(root):
        return None
    if (root is None or _map_here(root)) and (map_file := _nearest_map(start)) is not None:
        return _overview(map_file.parent.parent, map_file)
    if root is None:
        result = _overview(start, None)
        if result["projects"]:
            return result
    raise _outside_error(start)


def _project_lines(data: Overview) -> list[str]:
    projects = data["projects"]
    folder = clean_line(data["folder"], len(data["folder"]) or 1)
    if not projects:
        return [f"What's next? No projects with a Pulse in {folder}"]
    count = len(projects)
    noun = "project" if count == 1 else "projects"
    lines = [f"What's next? {count} {noun} in {folder}", ""]
    width = max(len(line["name"]) for line in projects)
    item_width = max((len(str(line["items"])) + len(" items") for line in projects if "items" in line), default=0)
    for line in projects:
        name = line["name"]
        if "private" in line:
            lines.append(name)
        elif "error" in line:
            lines.append(f"{name:<{width}}  {line['error']}")
        else:
            items = line["items"]
            noun = "item" if items == 1 else "items"
            handoff = f" · handoff: {line['handoff']}" if line["handoff"] else ""
            lines.append(
                f"{name:<{width}}  {f'{items} {noun}':<{item_width}} · Next: {line['next'] or '(none)'}{handoff}"
            )
    if data["not_in_map"]:
        lines.extend(("", f"Not in your map: {', '.join(data['not_in_map'])}"))
    return lines


def render_overview(data: Overview) -> str:
    """Show the project overview and tracked handoffs."""
    lines = _project_lines(data)
    if data["handoffs"] or data["handoffs_error"]:
        lines.extend(("", "Handoffs"))
        if data["handoffs_error"]:
            lines.append(data["handoffs_error"])
        for handoff in data["handoffs"]:
            check = "x" if handoff["settled"] else " "
            left = "?" if handoff["left"] is None else handoff["left"]
            detail = f" · {handoff['error']}" if handoff["error"] else ""
            lines.append(
                f"[{check}] {handoff['name']}  {left} of {handoff['total']} left"
                f" · {handoff['given']} · {handoff['reason']}{detail}"
            )
    return "\n".join(lines)
