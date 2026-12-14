"""Project discovery, accident checks and rule history for sk8r-guard."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from typing import Any

from sk8r import defaults
from sk8r.config import CONFIG_FILE, AgentsSettings
from sk8r.safewrite import read_regular, replace_file

GUARD_VERSION = 2
WORKSPACE_MAP = ".workspace/workspace.toml"
HANDOFF_FILE = "HANDOFF.md"  # the one file a chat opened in no project may write in any project
DEFAULT_RULES = (CONFIG_FILE, str(AgentsSettings().agreement), *(str(path) for path in AgentsSettings().entry_files))
HISTORY_SIZE = 10
Texts = dict[str, str | None]

# Variables that AI tools set for the commands they run.
AGENT_VARIABLES = (
    "CLAUDECODE",
    "CODEX_THREAD_ID",
    "CODEX_SANDBOX",
    "CODEX_SANDBOX_NETWORK_DISABLED",
    "CODEX_CI",
    "GEMINI_CLI",
    "CURSOR_AGENT",
)


class GuardError(RuntimeError):
    """The guard could not complete its check."""


@dataclass(frozen=True)
class Write:
    """An explicit write, deletion (including a move source), or folder visited by a command."""

    path: Path
    kind: str = "write"


@dataclass(frozen=True)
class Project:
    """A project root and the main checkout that identifies its Git worktrees."""

    root: Path
    main: Path
    name: str


def store_path() -> Path:
    """The history beside the user's defaults, outside projects."""
    return defaults.defaults_path().parent / "guard.json"


def rule_path(root: Path, name: str) -> Path:
    """Reject unsafe relative names, including names from an old history."""
    path = root / name
    if (
        not name
        or path == root
        or Path(name).anchor
        or ".." in Path(name).parts
        or any(":" in part for part in Path(name).parts)
    ):
        raise GuardError(f"Invalid rule file name: {name!r}")
    if not path.parent.resolve().is_relative_to(root):
        raise GuardError(f"The rule file {path} is outside the project.")
    return path


def read_store() -> tuple[bytes | None, dict[str, Any]]:
    """Read rule history, migrating 1.7.0 approved copies in memory."""
    raw = read_regular(store_path())
    if raw is None:
        return None, {"guard_version": GUARD_VERSION, "projects": {}}
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("projects"), dict):
        raise GuardError("guard.json has an unknown format.")
    if data.get("guard_version") == 1:
        for entry in data["projects"].values():
            entry["versions"] = [entry.pop("files")]
            entry["restore"] = 0
        data["guard_version"] = GUARD_VERSION
    if data.get("guard_version") != GUARD_VERSION:
        raise GuardError("guard.json has an unknown version.")
    return raw, data


def write_store(raw: bytes | None, data: dict[str, Any]) -> None:
    """Save the updated history atomically."""
    target = store_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    replace_file(target, raw, (json.dumps(data, ensure_ascii=False) + "\n").encode("utf-8"))


def key(path: Path) -> str:
    """Compare and store a path using the platform's case convention."""
    return os.path.normcase(str(path))


def normal_text(raw: bytes) -> str:
    """A policy file's text with LF line endings, so a CRLF checkout isn't a change."""
    return raw.decode("utf-8").replace("\r\n", "\n")


def locations(path: Path, kind: str = "write") -> tuple[Path, ...]:
    """Where a write lands: the folder entry itself and, through a link, the file it points to.

    Deleting or moving a link leaves the file it points to alone.
    """
    text = str(path)
    if "\0" in text or not path.is_absolute():
        raise GuardError(f"The guard can't tell which file {text!r} is.")
    if sys.platform == "win32":
        if text.startswith(("\\\\?\\", "\\\\.\\")):
            path = Path(text[4:].removeprefix("UNC\\"))
            if not path.is_absolute():
                raise GuardError(f"The guard can't tell which file {text!r} is.")
        if any(":" in part for part in path.parts[1:]):
            raise GuardError(f"{text} names an alternate data stream.")
        # Windows drops trailing dots and spaces, so "AGENTS.md." is AGENTS.md.
        path = Path(path.parts[0], *(part.rstrip(". ") or part for part in path.parts[1:]))
    try:
        entry = path.parent.resolve() / path.name if path.name not in ("", "..") else path.resolve()
        real = path.resolve()
    except (OSError, RuntimeError) as exc:
        raise GuardError(f"The guard can't follow {text}: {exc}") from exc
    return (entry,) if kind == "delete" else tuple(dict.fromkeys((entry, real)))


def main_checkout(root: Path) -> Path:
    """The main checkout of a linked worktree, or ``root`` itself."""
    link = root / ".git"
    try:
        if not link.is_file():
            return root
        text = link.read_text(encoding="utf-8").strip()
        if not text.startswith("gitdir:"):
            return root
        private = (root / text.removeprefix("gitdir:").strip()).resolve()
        common = private / "commondir"
        if not common.is_file():
            return root  # a submodule is its own project
        folder = (private / common.read_text(encoding="utf-8").strip()).resolve()
    except (OSError, ValueError, RuntimeError) as exc:
        raise GuardError(f"{link} can't be read: {exc}") from exc
    return folder.parent if folder.name == ".git" else root


def temporary_directory() -> Path:
    """Resolve the system temporary directory, which the guard ignores."""
    return Path(tempfile.gettempdir()).resolve()


def rule_settings(root: Path) -> tuple[bool, tuple[str, ...]]:
    """The off switch and the protected names, read from the current configuration."""
    try:
        config = tomllib.loads((root / CONFIG_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False, ()
    except (OSError, ValueError):
        return False, (CONFIG_FILE,)
    agents = config.get("agents")
    if not isinstance(agents, dict):
        return False, ()
    if agents.get("guard") == "off":
        return True, ()
    defaults = AgentsSettings()
    agreement = agents.get("agreement", str(defaults.agreement))
    entries = agents.get("entry_files", [str(path) for path in defaults.entry_files])
    if (
        not isinstance(agreement, str)
        or not isinstance(entries, list)
        or not all(isinstance(name, str) for name in entries)
    ):
        return False, (CONFIG_FILE,)
    names = (agreement, *entries)
    if any(not name or Path(name).anchor or Path(name) == Path(".") or ".." in Path(name).parts for name in names):
        return False, (CONFIG_FILE,)
    return False, tuple(dict.fromkeys((CONFIG_FILE, *(Path(name).as_posix() for name in names))))


def pass_advice(target: str) -> str:
    """Tell the AI when to use the named pass."""
    return (
        f"If the person asked for this in this chat, run `sk8r guard allow {target}` on its own and try again. "
        "If not, or if you aren't sure, ask them."
    )


class Guard:
    """One event's view of projects and rules."""

    def __init__(self, projects: dict[str, Any]) -> None:
        """Start the check with the saved rule history."""
        self.history = projects
        self.history_changed = False
        self.maps: dict[Path, dict[Path, str]] = {}
        self.settings: dict[Path, tuple[bool, tuple[str, ...]]] = {}

    @cached_property
    def temp(self) -> Path:
        """The system temporary directory for this event."""
        return temporary_directory()

    def rules(self, root: Path) -> tuple[bool, tuple[str, ...]]:
        """Read a project's current rule settings once per event."""
        if root not in self.settings:
            self.settings[root] = rule_settings(root)
        return self.settings[root]

    def mapped(self, path: Path) -> dict[Path, str]:
        """Projects from the nearest workspace map."""
        for folder in (path, *path.parents):
            name = folder / WORKSPACE_MAP
            if name.is_file():
                if folder not in self.maps:
                    projects = tomllib.loads(name.read_text(encoding="utf-8")).get("projects", {})
                    self.maps[folder] = {
                        (folder / entry["path"]).resolve(): str(entry.get("name", project))
                        for project, entry in projects.items()
                        if entry.get("path")
                    }
                return self.maps[folder]
        return {}

    def project(self, path: Path) -> Project | None:
        """Find the nearest project containing a resolved path."""
        if path.is_relative_to(self.temp):
            return None
        listed = self.mapped(path)
        for folder in (path, *path.parents):
            main = main_checkout(folder)
            if folder in listed or (folder / CONFIG_FILE).is_file() or (main / CONFIG_FILE).is_file():
                return Project(folder, main, listed.get(folder, main.name))
        return None

    def endangered(self, path: Path, project: Project | None) -> Path | None:
        """Find a project or its Git metadata removed by this target."""
        if project and path in (project.root, project.root / ".git") and not self.rules(project.root)[0]:
            return project.root
        known = self.mapped(path).keys() | {
            Path(entry["root"]) for entry in self.history.values() if not entry.get("enrolling")
        }
        for folder in known:
            if (
                folder.is_relative_to(path)
                and not folder.is_relative_to(self.temp)
                and folder.is_dir()
                and not self.rules(folder)[0]
            ):
                return folder
        if path.is_dir() and not path.is_symlink():
            children = [
                child
                for child in path.iterdir()
                if child.name != ".git"
                and child.is_dir()
                and not child.is_symlink()
                and not child.is_relative_to(self.temp)
            ]
            for folder in children:
                if self._named_project(folder):
                    return folder
            for parent in children:
                for folder in parent.iterdir():
                    if not folder.is_symlink() and not folder.is_relative_to(self.temp) and self._named_project(folder):
                        return folder
        return None

    def _named_project(self, folder: Path) -> bool:
        if not folder.is_dir():
            return False
        return (
            (folder / CONFIG_FILE).is_file()
            or (main_checkout(folder) / CONFIG_FILE).is_file()
            or folder in self.mapped(folder)
        ) and not self.rules(folder)[0]

    def check(self, start: Path, passes: set[str], writes: list[Write]) -> str | None:
        """Explain the first accident among the explicit writes, if any."""
        own = self.project(start)
        for write in writes:
            if write.kind == "enter":
                continue
            path = write.path
            if path.is_relative_to(self.temp):
                continue
            project = self.project(path)
            if write.kind == "delete" and (endangered := self.endangered(path, project)):
                return (
                    f"Changing {path} would remove or move project {endangered} or its .git. Ask the person to do it."
                )
            if project is None:
                continue
            off, names = self.rules(project.root)
            if off:
                continue
            elsewhere = not (own and project.main == own.main) and key(project.main) not in passes
            handoff = project.root / HANDOFF_FILE
            if elsewhere and not (own is None and write.kind == "write" and path == handoff):
                source = str(own.root) if own else f"{start} (outside any project)"
                plan = (
                    f"write a handoff the person can paste into a new chat in {project.root}"
                    if own
                    else f"write the plan into {handoff}"
                )
                return (
                    f"{path} is in project {project.root}. This chat started in {source}. "
                    f"Plan the change and {plan}, or offer to do it here. Only if they say to do it here, "
                    f'run `sk8r guard allow "{project.root}"` on its own and try again.'
                )
            if "rules" not in passes and any(
                path == (rule := project.root / name) or (write.kind == "delete" and rule.is_relative_to(path))
                for name in names
            ):
                return f"{path} is part of the team's rules. {pass_advice('rules')}"
        return None

    def observe(self, project: Project, *, after: bool, enrolling: bool = False, checkout: bool = False) -> list[str]:
        """Save a changed snapshot and report changes that happened during a command."""
        off, names = self.rules(project.root)
        if off:
            return []
        identity = key(project.root)
        entry = self.history.get(identity)
        versions: list[Texts] = entry["versions"] if entry else []
        previous = versions[-1] if versions else {}
        if enrolling and not after:
            names = tuple(dict.fromkeys((*names, *DEFAULT_RULES)))
        elif not names and (project.root / CONFIG_FILE).is_file():
            names = (CONFIG_FILE,)
        if not names and not (after and previous):
            return []
        current: Texts = {}
        for name in dict.fromkeys((*names, *(previous if after else ()))):
            raw = read_regular(rule_path(project.root, name))
            current[name] = None if raw is None else normal_text(raw)
        candidate = (
            enrolling and not (project.root / CONFIG_FILE).is_file() and project.root not in self.mapped(project.root)
        )
        if current == previous:
            if entry and entry.get("enrolling") and not candidate:
                entry["enrolling"] = False
                self.history_changed = True
            return []
        changed = [name for name in current if current[name] != previous.get(name)]
        undo = len(versions) - 1 if after and not checkout and versions and changed else None
        if undo is not None:
            # Files newly named in the config have no saved pre-command contents.
            changed = [name for name in changed if name in previous]
        versions.append(current)
        if len(versions) > HISTORY_SIZE:
            versions.pop(0)
            if undo is not None:
                undo = undo - 1 if undo > 0 else None
        self.history_changed = True
        self.history[identity] = {
            "root": str(project.root),
            "project": project.name,
            "versions": versions,
            "restore": undo,
            "enrolling": candidate,
        }
        return changed if after and undo is not None else []


def in_agent_session() -> bool:
    """Whether an AI tool started this command, as far as its environment says."""
    return any(os.environ.get(name) for name in AGENT_VARIABLES)


def now() -> str:
    """The current time, for saved copies."""
    return datetime.now(UTC).isoformat(timespec="seconds")
