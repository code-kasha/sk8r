"""sk8r-guard: may this AI write here? (DESIGN, "Phase 15: sk8r-guard").

The guard compares a project's policy files (``sk8r.toml``, the agreement and the entry files) with the copy their
owner approved, then checks the writer against that approved policy. The approved copy lives beside the user's
``defaults.toml``, outside every repository, so a commit never approves anything. Only AI writers are checked.

Anything that can't be read or decided raises :class:`GuardError`, and callers treat that as a refusal.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import Any

from sk8r import context_cache, defaults
from sk8r.config import CONFIG_FILE, Config, ConfigError, Teammate, parse_config
from sk8r.finish import log_name
from sk8r.git import GitError, run_git
from sk8r.patterns import matches_any
from sk8r.plan import Task, join_plans, parse_plan
from sk8r.programs import tool
from sk8r.questions import FOLDER
from sk8r.records import RecordsBranchError, resolve_records_branch
from sk8r.safewrite import SafeWriteError, read_regular, replace_file
from sk8r.taskcheck import uses_checks

GUARD_VERSION = 1
WORKSPACE_MAP = PurePosixPath(".workspace/workspace.toml")
# Project files that decide whether the guard runs. They are never an agent's to change.
TOOL_SETTINGS = (".claude/settings.json", ".claude/settings.local.json", ".codex/hooks.json", ".codex/config.toml")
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
    """The guard can't decide, so the write must not go ahead."""


@dataclass(frozen=True)
class Write:
    """One intended change. ``enter`` is a command that may change something in the folder, without saying what."""

    path: Path
    kind: str = "write"  # "write", "delete" (also the source of a move) or "enter"


@dataclass(frozen=True)
class Verdict:
    """Whether a write may go ahead, and the reason when it may not."""

    allowed: bool
    code: str = "allowed"
    message: str = ""
    project: str | None = None
    path: str | None = None

    def data(self) -> dict[str, Any]:
        """The verdict as versioned, JSON-ready facts."""
        return {
            "guard_version": GUARD_VERSION,
            "allowed": self.allowed,
            "code": self.code,
            "message": self.message,
            "project": self.project,
            "path": self.path,
        }


ALLOWED = Verdict(True)


@dataclass(frozen=True)
class Project:
    """A governed folder. ``main`` is the main checkout when ``root`` is a linked worktree; approvals belong to it."""

    root: Path
    main: Path
    name: str


@dataclass(frozen=True)
class Problem:
    """One way a project's policy files differ from what the owner approved."""

    code: str
    file: str
    message: str


def key(path: Path) -> str:
    """The spelling under which a folder is stored and compared."""
    return os.path.normcase(str(path))


def store_path() -> Path:
    """``guard.json`` beside the user's ``defaults.toml``, never inside a repository."""
    return defaults.defaults_path().parent / "guard.json"


def read_store() -> tuple[bytes | None, dict[str, Any]]:
    """The approved copies, with the bytes they were read from."""
    path = store_path()
    try:
        raw = read_regular(path)
        if raw is None:
            return None, {"guard_version": GUARD_VERSION, "projects": {}}
        data = json.loads(raw.decode("utf-8"))
    except (SafeWriteError, ValueError, RecursionError) as exc:
        raise GuardError(f"The approved agreements in {path} can't be read: {exc}") from exc
    projects = data.get("projects") if isinstance(data, dict) else None
    if not isinstance(projects, dict) or data.get("guard_version") != GUARD_VERSION:
        raise GuardError(f"The approved agreements in {path} have an unknown format.")
    for entry in projects.values():
        files = entry.get("files") if isinstance(entry, dict) else None
        if (
            not isinstance(files, dict)
            or not isinstance(files.get(CONFIG_FILE), str)
            or not isinstance(entry.get("root"), str)
            or not all(text is None or isinstance(text, str) for text in files.values())
        ):
            raise GuardError(f"The approved agreements in {path} have an unknown format.")
    return raw, data


def write_store(old: bytes | None, data: dict[str, Any]) -> None:
    """Save the approved copies, unless they changed since they were read."""
    path = store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        replace_file(path, old, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    except (OSError, SafeWriteError) as exc:
        raise GuardError(f"Cannot save {path}: {exc}") from exc


def policy_files(config: Config) -> tuple[str, ...]:
    """The files that hold the agreement and the rights it grants, relative to the project."""
    files = [CONFIG_FILE]
    if config.agents is not None:
        files += [str(config.agents.agreement), *(str(path) for path in config.agents.entry_files)]
    return tuple(dict.fromkeys(files))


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


def _declares_team(root: Path) -> bool:
    """Whether the folder has a ``sk8r.toml`` with a team; a file that can't be read counts as one."""
    path = root / CONFIG_FILE
    try:
        if not path.is_file():
            return path.is_symlink()
        return "agents" in tomllib.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return True


def same_name(left: str, right: str) -> bool:
    """Whether two relative paths name the same file; Windows and macOS ignore letter case."""
    return left == right or (sys.platform in ("win32", "darwin") and left.casefold() == right.casefold())


def _within(path: str, folder: str) -> bool:
    if sys.platform in ("win32", "darwin"):
        path, folder = path.casefold(), folder.casefold()
    return folder == "." or path == folder or path.startswith(folder + "/")


def _matches(patterns: Iterable[str], path: str) -> bool:
    patterns = tuple(patterns)
    if matches_any(patterns, path):
        return True
    return sys.platform in ("win32", "darwin") and matches_any(
        tuple(pattern.casefold() for pattern in patterns), path.casefold()
    )


def find_teammate(config: Config, model: str) -> tuple[str, Teammate] | None:
    """The teammate a model name stands for, without a context-window suffix or a release date."""
    plain = re.sub(r"\[[^\]]*\]$", "", model.strip())
    for name in (model, plain, re.sub(r"-\d{8}$", "", plain)):
        if found := config.teammate(name):
            return found
        if name in config.teammates:
            return name, config.teammates[name]
    return None


class Guard:
    """One check's view of the disk: the store, the workspace maps and each project are read once."""

    def __init__(self) -> None:
        """Start with nothing read."""
        self._maps: dict[Path, dict[str, str]] = {}
        self._policies: dict[str, tuple[list[Problem], Config | None]] = {}
        self._claims: dict[str, tuple[str | None, str | None, tuple[Task, ...]]] = {}

    @cached_property
    def store(self) -> dict[str, Any]:
        """The approved copy of every project, by folder."""
        return read_store()[1]["projects"]

    def _map(self, folder: Path) -> dict[str, str]:
        """The projects listed in a workspace's map, by folder."""
        if folder not in self._maps:
            found = {}
            path = folder.joinpath(*WORKSPACE_MAP.parts)
            try:
                if path.is_file():
                    projects = tomllib.loads(path.read_bytes().decode("utf-8")).get("projects", {})
                    for name, entry in projects.items():
                        if location := entry.get("path"):
                            found[key((folder / location).resolve())] = str(entry.get("name", name))
            except (OSError, ValueError, AttributeError, TypeError, RuntimeError) as exc:
                raise GuardError(f"The workspace map {path} can't be read: {exc}") from exc
            self._maps[folder] = found
        return self._maps[folder]

    def mapped(self, path: Path) -> dict[str, str]:
        """The map of the nearest workspace above ``path``, or nothing."""
        for folder in (path, *path.parents):
            if folder.joinpath(*WORKSPACE_MAP.parts).is_file():
                return self._map(folder)
        return {}

    def project(self, path: Path) -> Project | None:
        """The nearest governed project that holds a resolved ``path``."""
        listed = self.mapped(path)
        for folder in (path, *path.parents):
            main = folder
            if (folder / ".git").exists():
                main = main_checkout(folder)
            for candidate in dict.fromkeys((key(folder), key(main))):
                if candidate in self.store:
                    return Project(folder, main, str(self.store[candidate].get("project", folder.name)))
                if candidate in listed:
                    return Project(folder, main, listed[candidate])
            if (folder / ".git").exists() and _declares_team(folder):
                return Project(folder, main, folder.name)
        return None

    def policy(self, project: Project) -> tuple[list[Problem], Config | None]:
        """The differences from the approved copy, and the approved settings when there are none."""
        name = key(project.root)
        if name not in self._policies:
            self._policies[name] = self._policy(project)
        return self._policies[name]

    def _policy(self, project: Project) -> tuple[list[Problem], Config | None]:
        entry = self.store.get(key(project.main)) or self.store.get(key(project.root))
        if entry is None:
            return [self._unapproved(project)], None
        problems = []
        for file, approved in entry["files"].items():
            path = project.root.joinpath(*PurePosixPath(file).parts)
            try:
                raw = read_regular(path)
                current = None if raw is None else normal_text(raw)
            except (SafeWriteError, UnicodeDecodeError) as exc:
                problems.append(Problem("agreement-unreadable", file, f"{file} can't be read: {exc}"))
                continue
            if current is None and approved is not None:
                problems.append(Problem("agreement-missing", file, f"{file} is missing."))
            elif current != approved:
                reason = "isn't part of" if approved is None else "differs from"
                problems.append(Problem("agreement-changed", file, f"{file} {reason} the approved version."))
        if problems:
            return problems, None
        try:
            return [], parse_config(tomllib.loads(entry["files"][CONFIG_FILE]), source=project.root / CONFIG_FILE)
        except (ConfigError, ValueError) as exc:
            return [
                Problem("agreement-unreadable", CONFIG_FILE, f"The approved {CONFIG_FILE} isn't valid: {exc}")
            ], None

    def _unapproved(self, project: Project) -> Problem:
        path = project.root / CONFIG_FILE
        if not path.is_file():
            return Problem(
                "agreement-missing", CONFIG_FILE, f"{CONFIG_FILE} is missing, so nobody is allowed to write."
            )
        try:
            config = parse_config(tomllib.loads(path.read_bytes().decode("utf-8")), source=path)
        except (ConfigError, OSError, ValueError) as exc:
            return Problem("agreement-unreadable", CONFIG_FILE, f"{CONFIG_FILE} can't be used: {exc}")
        if config.agents is None or config.agents.lead is None:
            return Problem("agreement-missing", CONFIG_FILE, f"{CONFIG_FILE} names no lead, so there is no agreement.")
        agreement = str(config.agents.agreement)
        if not project.root.joinpath(*config.agents.agreement.parts).is_file():
            return Problem("agreement-missing", agreement, f"{agreement} is missing.")
        return Problem(
            "not-approved", agreement, "The owner hasn't approved this project's agreement on this computer."
        )

    def check(self, agent: str | None, writes: Iterable[Write]) -> Verdict:
        """The first refusal among ``writes``, or an allowed verdict."""
        for write in writes:
            for place in locations(write.path, write.kind):
                verdict = self._check(agent, place, write.kind)
                if not verdict.allowed:
                    return verdict
        return ALLOWED

    def _check(self, agent: str | None, path: Path, kind: str) -> Verdict:
        if kind != "enter" and (reason := self._shared_policy(path, kind)):
            return Verdict(False, "policy-file", f"{path}: {reason}", None, str(path))
        project = self.project(path)
        if project is None:
            return ALLOWED
        relative = path.relative_to(project.root).as_posix()

        def refuse(code: str, message: str) -> Verdict:
            return Verdict(False, code, f"{project.name}: {message}", project.name, str(path))

        problems, config = self.policy(project)
        if problems or config is None:
            return refuse(problems[0].code, describe_problems(project, problems))
        agents = config.agents
        if agents is None or agents.lead is None:
            return refuse("agreement-missing", f"The approved {CONFIG_FILE} names no lead.")
        if agents.guard == "off":
            return ALLOWED
        ask = f"Ask the lead, {agents.lead}, to add the task to this project's plan."
        if not agent:
            return refuse("agent-unknown", f"The guard can't tell which model is writing. {ask}")
        found = find_teammate(config, agent)
        if found is None:
            return refuse("agent-not-listed", f"{agent} isn't in this project's team. {ask}")
        name, mate = found
        identifier = mate.identifier(name)
        if not mate.active:
            return refuse("agent-inactive", f"{identifier} is a former teammate here. {ask}")
        if kind == "enter":
            return ALLOWED
        owned = (*policy_files(config), ".git", *TOOL_SETTINGS)
        for file in owned:
            inside = _within(file, relative) if kind == "delete" else False
            if inside or _within(relative, file):
                return refuse("policy-file", f"{file} is the owner's. Propose the change and let the owner make it.")
        return self._permission(project, config, name, mate, relative, path, kind, refuse)

    def _shared_policy(self, path: Path, kind: str) -> str | None:
        """Why ``path`` is nobody's to change through an agent, whatever project it is in."""
        shared = {
            store_path(): "the guard's approved agreements are the owner's.",
            context_cache.home("CLAUDE_CONFIG_DIR", Path.home() / ".claude") / "settings.json": "it holds the guard.",
            context_cache.home("CODEX_HOME", Path.home() / ".codex") / "hooks.json": "it holds the guard.",
            context_cache.home("CODEX_HOME", Path.home() / ".codex") / "config.toml": "it can turn the guard off.",
        }
        name = key(path)
        for file, reason in shared.items():
            target = key(file.resolve())
            if name == target or (kind == "delete" and target.startswith(name.rstrip(os.sep) + os.sep)):
                return reason
        if same_name("/".join(path.parts[-2:]), str(WORKSPACE_MAP)):
            return "the workspace map is the owner's."
        # A second name for an approved file changes that file too.
        try:
            status = path.stat() if path.is_file() else None
        except OSError as exc:
            raise GuardError(f"{path} can't be inspected: {exc}") from exc
        if status is not None and status.st_nlink > 1 and kind == "write":
            for entry in self.store.values():
                for file in entry["files"]:
                    try:
                        if os.path.samestat(status, Path(entry["root"], file).stat()):
                            return f"it is another name for {file} in {entry.get('project')}."
                    except OSError:
                        continue
        if kind == "delete":
            inside = name.rstrip(os.sep) + os.sep
            roots = {folder: str(entry.get("project")) for folder, entry in self.store.items()} | self.mapped(path)
            for folder, project in roots.items():
                if folder == name or folder.startswith(inside):
                    return f"it holds the project {project}."
        return None

    def claims(self, project: Project, config: Config) -> tuple[str | None, str | None, tuple[Task, ...]]:
        """The current branch, the records branch and the open tasks in the committed plan that claim the current one."""
        name = key(project.root)
        if name not in self._claims:
            self._claims[name] = self._read_claims(project.root, config)
        return self._claims[name]

    def _read_claims(self, root: Path, config: Config) -> tuple[str | None, str | None, tuple[Task, ...]]:
        if not (root / ".git").exists():
            return None, None, ()
        try:
            branch = run_git(["symbolic-ref", "--quiet", "--short", "HEAD"], root).strip()
        except GitError:
            branch = None  # a detached checkout is on no branch
        try:
            records = resolve_records_branch(root, config.project)
        except (GitError, RecordsBranchError):
            return branch, None, ()
        names = [str(path) for path in config.project.plans]
        asked = "".join(f"refs/heads/{records}:{name}\n" for name in names)
        try:
            raw = subprocess.run(
                [tool("git"), "-c", "core.fsmonitor=false", "cat-file", "--batch"],
                cwd=root,
                input=asked.encode("utf-8"),
                capture_output=True,
                check=True,
            ).stdout
            parts = []
            for name in names:
                header, _, raw = raw.partition(b"\n")
                if header.endswith(b" missing"):
                    continue
                size = int(header.rsplit(b" ", 1)[1])
                parts.append((name, parse_plan(raw[:size].decode("utf-8"), config)))
                raw = raw[size + 1 :]
        except (OSError, subprocess.SubprocessError, ValueError, IndexError) as exc:
            raise GuardError(f"The claims in {root} can't be read: {exc}") from exc
        tasks = join_plans(parts).tasks if parts else ()
        claimed = tuple(task for task in tasks if branch and not task.completed and task.field("branch") == branch)
        return branch, records, claimed

    def _permission(
        self,
        project: Project,
        config: Config,
        name: str,
        mate: Teammate,
        relative: str,
        path: Path,
        kind: str,
        refuse: Any,
    ) -> Verdict:
        agents = config.agents
        assert agents is not None
        branch, records, claimed = self.claims(project, config)
        identifier = mate.identifier(name)
        mine = [task for task in claimed if task.assignee == identifier]
        others = [task for task in claimed if task.assignee not in (None, identifier)]
        if others:
            return refuse(
                "claimed", f"{others[0].assignee} is working on branch {branch}. Wait for its handoff, or ask the lead."
            )
        lead = identifier == agents.lead
        if _matches(config.records(), relative):
            if not lead:
                return refuse("record", f"{relative} is a record, and only the lead, {agents.lead}, changes records.")
            if records is not None and branch != records:
                return refuse("record", f"{relative} is a record, and records change only on {records}.")
        exists = path.exists() or path.is_symlink()
        if kind == "write" and not exists and _matches(agents.never_create, relative):
            return refuse("never-create", f"Nobody creates {relative} here (never_create).")
        if lead:
            return ALLOWED
        allowed = [*mate.may_create, *(pattern for task in mine for pattern in task.may_create)]
        if uses_checks(config, identifier):
            allowed += [f"{FOLDER}/*.md", log_name(config, identifier)]
        if matches_any(allowed, relative) or (mine and exists):
            return ALLOWED
        return refuse(
            "not-permitted",
            f"{identifier} may not {'create' if not exists else 'change'} {relative} "
            f"(may_create: {', '.join(allowed) or 'nothing'}). Ask the lead, {agents.lead}.",
        )


def describe_problems(project: Project, problems: list[Problem]) -> str:
    """What is wrong with the agreement, and what the owner does about it. Agents leave it to them."""
    text = " ".join(problem.message for problem in problems)
    codes = {problem.code for problem in problems}
    folder = f'"{project.main}"' if " " in str(project.main) else str(project.main)
    if codes == {"not-approved"}:
        return f"{text} Owner: review it and run `sk8r guard approve --project {folder}` in a terminal."
    if "not-approved" not in codes and "agreement-changed" in codes:
        return (
            f"{text} Stop and tell the owner now. Owner: run `sk8r guard restore --project {folder}` to get the approved "
            f"version back, or `sk8r guard approve --project {folder}` if the change is yours."
        )
    return f"{text} Stop and tell the owner, who can restore or supply the approved file. Don't write one yourself."


def in_agent_session() -> bool:
    """Whether an AI tool started this command, as far as its environment says."""
    return any(os.environ.get(name) for name in AGENT_VARIABLES)


def now() -> str:
    """The current time, for approvals."""
    return datetime.now(UTC).isoformat(timespec="seconds")
