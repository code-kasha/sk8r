"""Loading and validating a repository's ``sk8r.toml``.

Every value is type-checked and unknown keys are rejected, so typos surface as
errors instead of silently doing nothing. All problems are collected and
reported together, each with the exact location of the offending key. Tabs are
counted from 1 in locations, matching the order of ``[[run.<profile>.tabs]]``.

Nothing here runs commands: ``[run]`` commands are validated and stored only.
"""

from __future__ import annotations

import difflib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from sk8r.paths import PathError, resolve_inside, validate_relative
from sk8r.patterns import PatternError, validate_pattern

CONFIG_FILE = "sk8r.toml"
CONFIG_PREVIEW_HINT = "Preview briefing setup with `sk8r pack init --dry-run` or app setup with `sk8r run --dry-run`."
SCHEMA_VERSION = 1
CONTEXT_TOOLS = ("claude", "codex", "agy")

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_NAME_RULE = "use letters, digits, '-' and '_', starting with a letter or digit"

Command = tuple[str, ...]
Commands = tuple[Command, ...]

_DEFAULT_PLAN = PurePosixPath("TODO.md")
_DEFAULT_PACK = PurePosixPath("docs/context-pack.md")
_DEFAULT_PACK_RULES = PurePosixPath("docs/context-pack-rules.md")
PROJECT_KINDS = ("code", "general")
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@+\[\]-]*")
_DEFAULT_AGREEMENT = PurePosixPath("AGENTS.md")
_DEFAULT_ENTRY_FILES: tuple[PurePosixPath, ...] = ()
_LOG_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.md")
_TEAMMATE_KEYS = (
    "display_name",
    "model",
    "maker",
    "role",
    "strengths",
    "delivery",
    "email",
    "trailer",
    "may_create",
    "active",
    "local",
    "log",
)


@dataclass(frozen=True)
class Issue:
    """One problem in a settings file: the dotted location of the key and what is wrong with it."""

    location: str
    message: str

    def __str__(self) -> str:
        return f"{self.location}: {self.message}" if self.location else self.message


# auto (D20): T3's settings when the T3 project is known, otherwise t3.json.
T3_MODES = ("auto", "file", "settings", "tool", "both", "off")


class ConfigError(Exception):
    """``sk8r.toml`` is missing, unreadable or invalid."""

    def __init__(self, source: Path | str, issues: list[Issue]) -> None:
        """Record every problem found in ``source``; the message lists them all."""
        self.source = source
        self.issues = list(issues)
        super().__init__(self.describe())

    def describe(self) -> str:
        """Return the message for the user: one line for one problem, a list for several."""
        if len(self.issues) == 1:
            return f"{self.source}: {self.issues[0]}"
        lines = [f"{self.source} has {len(self.issues)} problems:"]
        lines += [f"  {issue}" for issue in self.issues]
        return "\n".join(lines)


FOLDER_BASES = ("home", "documents", "appdata", "localappdata", "saved_games")
DEFAULT_MAX_SIZE = 2_000_000_000  # 2 GB
_SIZE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(B|KB|MB|GB|TB)\s*$", re.IGNORECASE)
_UNITS = {"B": 1, "KB": 10**3, "MB": 10**6, "GB": 10**9, "TB": 10**12}
_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[/\\]|/|~/)")


def parse_size(text: str) -> int | None:
    """``"5 GB"`` as bytes (decimal units: 1 GB is 1,000,000,000 bytes), or ``None``."""
    match = _SIZE.match(text)
    if match is None:
        return None
    return int(float(match[1]) * _UNITS[match[2].upper()])


@dataclass(frozen=True)
class FolderSpec:
    """One ``[folders.<name>]`` table: a folder outside the project that it owns (Phase 8, D37).

    ``path`` is relative to ``base`` when a base is given, and otherwise absolute (a drive or ``/``
    path, or ``~/``); the user's ``defaults.toml`` may override it per machine.
    """

    name: str
    path: str
    base: str | None = None
    include: tuple[str, ...] = ("**",)
    exclude: tuple[str, ...] = ()
    max_size: int = DEFAULT_MAX_SIZE
    private: bool = False
    holds: str = ""

    def declared(self) -> str:
        """The location as declared, the same on every machine."""
        return f"{self.base}/{self.path}" if self.base else self.path


@dataclass(frozen=True)
class ProjectSettings:
    """The ``[project]`` table: the name, the records branch and the repository-relative record paths."""

    name: str
    records_branch: str = "main"
    records_branch_explicit: bool = False
    plan_explicit: bool = False
    pack_explicit: bool = False
    plan: PurePosixPath = _DEFAULT_PLAN
    pack: PurePosixPath = _DEFAULT_PACK
    pack_rules: PurePosixPath = _DEFAULT_PACK_RULES
    kind: str = "code"  # "general": a project that is not code; no run kit (Phase 8)
    log: PurePosixPath | None = None  # the project's dated log, when it keeps one
    extra_plans: tuple[PurePosixPath, ...] = ()  # the plan files after the first, when plan is a list (P1)

    @property
    def plans(self) -> tuple[PurePosixPath, ...]:
        """Every plan file, in the order the plan is read: ``plan`` first, then the rest of the list."""
        return (self.plan, *self.extra_plans)


@dataclass(frozen=True)
class PackSettings:
    """The ``[pack]`` table: the size limit, the two marker lines and how much the block lists."""

    max_bytes: int = 10000
    start_marker: str = "<!-- context-pack:auto:start -->"
    end_marker: str = "<!-- context-pack:auto:end -->"
    # Off by default: a commit list changes with every commit, so enabling it puts a pack change in every commit.
    recent_commits: int = 0
    next_tasks: int = 5
    next_tasks_each: int = 3
    phase_prefixes: tuple[str, ...] = ("Before Phase", "Phase ")
    # G3: cut task titles longer than this, with an ellipsis; 0 (the default) keeps them whole.
    max_task_chars: int = 0


@dataclass(frozen=True)
class Teammate:
    """A ``[teammates.<key>]`` entry; plan assignees match ``model`` when set, otherwise the key.

    The keys after ``model`` belong to the agents kit (Step 4.2) and are all optional.
    """

    display_name: str
    maker: str
    model: str | None = None
    role: str = ""
    strengths: tuple[str, ...] = ()
    delivery: str = ""
    email: str | None = None
    trailer: str | None = None
    may_create: tuple[str, ...] = ()
    active: bool = True
    local: bool = False  # runs on the user's own computer: its tasks may carry checks (D56)
    log: str | None = None  # the name of its own log in .team/logs (Step 11.1)

    def log_file(self, key: str) -> str:
        """The name of this teammate's own log: ``log`` when set, otherwise made from its key."""
        return self.log or f"builder-{re.sub(r'[^A-Za-z0-9._-]+', '-', key)}.md"

    def identifier(self, key: str) -> str:
        """The name the plan uses for this teammate: ``model`` when set, otherwise its key."""
        return self.model or key

    def trailer_text(self, key: str) -> str:
        """The ``Co-Authored-By`` value: ``trailer`` when set, else name, identifier and email."""
        if self.trailer:
            return self.trailer
        return f"{self.display_name} ({self.identifier(key)}) <{self.email or 'email'}>"


@dataclass(frozen=True)
class AgentsSettings:
    """The ``[agents]`` table: the lead, the agreement and entry files, records and shared rules.

    ``lead`` is a teammate identifier. ``records`` and ``never_create`` are patterns
    (see :mod:`sk8r.patterns`); ``checks`` are shown to people and agents, never run.
    """

    lead: str | None = None
    agreement: PurePosixPath = _DEFAULT_AGREEMENT
    entry_files: tuple[PurePosixPath, ...] = _DEFAULT_ENTRY_FILES
    log: PurePosixPath | None = None
    records: tuple[str, ...] = ()
    never_create: tuple[str, ...] = ()
    checks: tuple[str, ...] = ()
    guard: str = "on"  # "off" stops sk8r-guard here, as soon as the setting is read (Phase 15)
    entry_files_explicit: bool = False


@dataclass(frozen=True)
class Tab:
    """One tab of a run profile: its title, repository-relative folder and commands in order."""

    title: str
    dir: PurePosixPath
    commands: Commands
    preview_url: str | None = None
    check_url: str | None = None
    check_timeout: float = 60


@dataclass(frozen=True)
class Setup:
    """One explicitly confirmed dependency setup, with optional readiness evidence."""

    description: str
    dir: PurePosixPath
    commands: Commands
    ready: tuple[PurePosixPath, ...] = ()
    inputs: tuple[PurePosixPath, ...] = ()
    sqlite_database: PurePosixPath | None = None


@dataclass(frozen=True)
class Variant:
    """A named variation of a profile that replaces the commands of some tabs, keyed by tab title."""

    name: str
    description: str
    replace: dict[str, Commands]


@dataclass(frozen=True)
class RunProfile:
    """A ``[run.<name>]`` profile: tabs to start, paths it requires (with a hint when missing) and variants."""

    name: str
    description: str
    requires: tuple[PurePosixPath, ...]
    hint: str
    tabs: tuple[Tab, ...]
    variants: dict[str, Variant]
    setup: tuple[Setup, ...] = ()
    setup_on_worktree: bool = False
    env: dict[str, Any] | None = None


@dataclass(frozen=True)
class Config:
    """A validated ``sk8r.toml``; ``source`` is the file it was read from (or a label for a committed one)."""

    source: Path
    schema_version: int
    project: ProjectSettings
    run: dict[str, RunProfile]
    pack: PackSettings = PackSettings()
    teammates: dict[str, Teammate] = field(default_factory=dict)
    t3_register: str = "auto"
    agents: AgentsSettings | None = None  # None when sk8r.toml has no [agents] table
    folders: dict[str, FolderSpec] = field(default_factory=dict)  # [folders.<name>], Phase 8
    checkpoints_dir: str | None = None  # [checkpoints] dir: absolute or ~/
    share_include: tuple[PurePosixPath, ...] = ()  # [share] include: explicit project files
    compaction_tokens: dict[str, dict[str, int]] = field(default_factory=dict)
    pulse: str | None = None  # [plan] pulse: the title of the root plan file's generated Pulse section (P3)
    warn_at_tokens: int | None = None
    measure_budget: bool = True

    def teammate(self, identifier: str) -> tuple[str, Teammate] | None:
        """The ``(key, teammate)`` whose identifier is ``identifier``, or ``None``."""
        return next(((k, m) for k, m in self.teammates.items() if m.identifier(k) == identifier), None)

    def records(self) -> tuple[str, ...]:
        """Every record pattern: the automatic records, then ``[agents] records``.

        Automatic: the plan, the pack and its rules, the project's log, and with ``[agents]`` the agreement,
        the entry files and the log. ``sk8r.toml``'s ``[agents]`` and ``[teammates]``
        tables are records too, but only those tables, so they are not listed as a path.
        """
        project = self.project
        paths = [*project.plans, project.pack, project.pack_rules]
        paths += [project.log] if project.log is not None else []
        if self.agents is not None:
            paths += [self.agents.agreement, *self.agents.entry_files]
            paths += [self.agents.log] if self.agents.log else []
        names = [str(path) for path in paths]
        names += list(self.agents.records) if self.agents else []
        return tuple(dict.fromkeys(names))


def load_config(root: Path) -> Config:
    """Read and validate ``sk8r.toml`` at the repository root ``root``."""
    source = root / CONFIG_FILE
    try:
        resolve_inside(root, PurePosixPath(CONFIG_FILE))
    except PathError as exc:
        raise ConfigError(source, [Issue("", str(exc))]) from exc
    if not source.is_file():
        raise ConfigError(source, [Issue("", f"no {CONFIG_FILE} found at the repository root. {CONFIG_PREVIEW_HINT}")])
    try:
        text = source.read_bytes().decode("utf-8")
    except OSError as exc:
        raise ConfigError(source, [Issue("", f"cannot be read: {exc}")]) from exc
    except UnicodeDecodeError as exc:
        raise ConfigError(source, [Issue("", f"is not valid UTF-8: {exc}")]) from exc
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(source, [Issue("", f"is not valid TOML: {exc}")]) from exc
    return parse_config(data, source=source, root=root)


def parse_config(data: dict[str, Any], *, source: Path, root: Path | None = None) -> Config:
    """Validate already-parsed TOML data.

    When ``root`` is given, configured paths are also resolved on disk and
    rejected if a link leads outside the repository.
    """
    import copy

    from sk8r.defaults import load

    user = load()
    data = copy.deepcopy(data)
    if isinstance(data.get("t3", {}), dict):
        data.setdefault("t3", {}).setdefault("register", user.get("t3.register", "auto"))
    for profile in (data.get("run", {}) if isinstance(data.get("run", {}), dict) else {}).values():
        if not isinstance(profile, dict):
            continue
        for tab in profile.get("tabs", []):
            if isinstance(tab, dict):
                tab.setdefault("check_timeout", user.get("run.check_timeout", 60))
        if isinstance(profile.get("env"), dict):
            extra = {k.removeprefix("env.defaults."): v for k, v in user.items() if k.startswith("env.defaults.")}
            if isinstance(profile["env"].get("defaults", {}), dict):
                profile["env"]["defaults"] = {**extra, **profile["env"].get("defaults", {})}
            if extra and isinstance(profile["env"].get("required", []), list):
                profile["env"]["required"] = list(dict.fromkeys([*profile["env"].get("required", []), *extra]))
    validator = _Validator(root)
    config = validator.config(data, source)
    if validator.issues or config is None:
        raise ConfigError(source, validator.issues)
    return config


def parse_context_settings(data: dict[str, Any], source: Path) -> tuple[dict[str, dict[str, int]], int | None]:
    """Read just the hook's settings without loading user defaults or resolving project paths."""
    if type(data.get("schema_version")) is not int or data["schema_version"] != SCHEMA_VERSION:
        raise ConfigError(source, [Issue("schema_version", f"must be {SCHEMA_VERSION}")])
    validator = _Validator(None)
    result = validator.context(data.get("context", {}))
    # A typo in the warning threshold leaves the default warning available.
    issues = [issue for issue in validator.issues if issue.location != "context.warn_at_tokens"]
    if issues:
        raise ConfigError(source, issues)
    return result


def _join(location: str, key: str) -> str:
    return f"{location}.{key}" if location else key


def _type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "a boolean"
    if isinstance(value, int):
        return "an integer"
    if isinstance(value, float):
        return "a number"
    if isinstance(value, str):
        return "a string"
    if isinstance(value, list):
        return "an array"
    if isinstance(value, dict):
        return "a table"
    return type(value).__name__


class _Validator:
    def __init__(self, root: Path | None) -> None:
        self.root = root
        self.issues: list[Issue] = []

    def problem(self, location: str, message: str) -> None:
        self.issues.append(Issue(location, message))

    # Generic checks -----------------------------------------------------

    def table(self, value: Any, location: str) -> dict[str, Any] | None:
        if not isinstance(value, dict):
            self.problem(location, f"must be a table, not {_type_name(value)}")
            return None
        return value

    def keys(
        self, table: dict[str, Any], location: str, allowed: tuple[str, ...], required: tuple[str, ...] = ()
    ) -> None:
        for key in table:
            if key not in allowed:
                close = difflib.get_close_matches(key, allowed, n=1)
                hint = f"; did you mean '{close[0]}'?" if close else f"; expected one of: {', '.join(allowed)}"
                self.problem(_join(location, key), f"unknown key{hint}")
        for key in required:
            if key not in table:
                self.problem(_join(location, key), "is required")

    def string(self, value: Any, location: str, *, allow_empty: bool = True) -> str | None:
        if not isinstance(value, str):
            self.problem(location, f"must be a string, not {_type_name(value)}")
            return None
        if not allow_empty and not value.strip():
            self.problem(location, "must not be empty")
            return None
        return value

    def name(self, value: Any, location: str) -> str | None:
        text = self.string(value, location, allow_empty=False)
        if text is not None and not _NAME.match(text):
            self.problem(location, f"'{text}' is not a valid name; {_NAME_RULE}")
            return None
        return text

    def path(self, value: Any, location: str) -> PurePosixPath | None:
        text = self.string(value, location)
        if text is None:
            return None
        try:
            relative = validate_relative(text)
            if self.root is not None:
                resolve_inside(self.root, relative)
        except PathError as exc:
            self.problem(location, f"'{text}' {exc}")
            return None
        return relative

    def commands(self, value: Any, location: str) -> Commands | None:
        example = 'e.g. [["pnpm", "web"]]'
        if not isinstance(value, list) or not value:
            self.problem(location, f"must be a non-empty array of commands, {example}")
            return None
        if all(isinstance(item, str) for item in value):
            self.problem(location, f"must be an array of commands, each an array of arguments, {example}")
            return None
        result: list[Command] = []
        for index, command in enumerate(value, start=1):
            where = f"{location}[{index}]"
            if not isinstance(command, list) or not command:
                self.problem(where, f"must be a non-empty array of arguments, {example}")
                continue
            if not all(isinstance(argument, str) for argument in command):
                self.problem(where, "every argument must be a string")
                continue
            if not command[0].strip():
                self.problem(where, "the program name must not be empty")
                continue
            result.append(tuple(command))
        return tuple(result) if len(result) == len(value) else None

    # The schema ---------------------------------------------------------

    def config(self, data: dict[str, Any], source: Path) -> Config | None:
        version = data.get("schema_version")
        if isinstance(version, int) and not isinstance(version, bool) and version != SCHEMA_VERSION:
            self.problem("schema_version", f"unsupported version {version}; this sk8r reads version {SCHEMA_VERSION}")
            return None  # other checks would describe a schema we do not know
        self.keys(
            data,
            "",
            (
                "schema_version",
                "project",
                "run",
                "pack",
                "teammates",
                "t3",
                "agents",
                "folders",
                "checkpoints",
                "share",
                "context",
                "budget",
                "plan",
            ),
            ("schema_version", "project"),
        )
        if "schema_version" in data and (isinstance(version, bool) or not isinstance(version, int)):
            self.problem("schema_version", f"must be an integer, not {_type_name(version)}")
        project = self.project(data["project"]) if "project" in data else None
        run: dict[str, RunProfile] = {}
        if "run" in data:
            run_table = self.table(data["run"], "run")
            if run_table is not None:
                for name, value in run_table.items():
                    profile = self.profile(name, value)
                    if profile is not None:
                        run[name] = profile
        pack = self.pack_settings(data.get("pack", {}))
        teammates = self.teammates(data.get("teammates", {}))
        agents = self.agents(data["agents"], teammates) if "agents" in data else None
        folders = self.folders(data.get("folders", {}))
        checkpoints_dir = self.checkpoints(data["checkpoints"]) if "checkpoints" in data else None
        share_include = self.share(data["share"]) if "share" in data else ()
        compaction_tokens, warn_at_tokens = self.context(data.get("context", {}))
        budget = self.table(data.get("budget", {}), "budget")
        measure_budget = True
        if budget is not None:
            self.keys(budget, "budget", ("measure", "enforce"))
            mode = budget.get("measure", "on")
            if mode not in ("on", "off"):
                self.problem("budget.measure", "must be on or off")
            measure_budget = mode == "on"
            if budget.get("enforce", "off") != "off":
                self.problem("budget.enforce", "only off is available")
        pulse = None
        plan_table = self.table(data.get("plan", {}), "plan")
        if plan_table is not None:
            self.keys(plan_table, "plan", ("pulse",), ())
            if "pulse" in plan_table:
                pulse = self.string(plan_table["pulse"], "plan.pulse", allow_empty=False)
        t3 = self.table(data.get("t3", {}), "t3")
        mode = "auto"
        if t3 is not None:
            self.keys(t3, "t3", ("register",), ())
            mode = t3.get("register", "auto")
            if mode not in T3_MODES:
                self.problem("t3.register", "must be auto, file, settings, tool, both or off")
        if self.issues or project is None:
            return None
        return Config(
            source=source,
            schema_version=SCHEMA_VERSION,
            project=project,
            run=run,
            pack=pack,
            teammates=teammates,
            t3_register=mode,
            agents=agents,
            folders=folders,
            checkpoints_dir=checkpoints_dir,
            share_include=share_include,
            compaction_tokens=compaction_tokens,
            pulse=pulse,
            warn_at_tokens=warn_at_tokens,
            measure_budget=measure_budget,
        )

    def context(self, value: Any) -> tuple[dict[str, dict[str, int]], int | None]:
        table = self.table(value, "context")
        result: dict[str, dict[str, int]] = {}
        if table is None:
            return result, None
        self.keys(table, "context", ("compaction_tokens", "warn_at_tokens"))
        warning = (
            self.token_count(table["warn_at_tokens"], "context.warn_at_tokens") if "warn_at_tokens" in table else None
        )
        location = "context.compaction_tokens"
        tools = self.table(table.get("compaction_tokens", {}), location)
        if tools is None:
            return result, warning
        self.keys(tools, location, CONTEXT_TOOLS)
        for tool in CONTEXT_TOOLS:
            if tool not in tools:
                continue
            models = self.table(tools[tool], f"{location}.{tool}")
            limits: dict[str, int] = {}
            for model, point in (models or {}).items():
                where = f"{location}.{tool}.{model}"
                if not _MODEL_ID.fullmatch(model):
                    self.problem(where, "must be a model identifier")
                if (count := self.token_count(point, where)) is not None:
                    limits[model] = count
            result[tool] = limits
        return result, warning

    def token_count(self, value: Any, location: str) -> int | None:
        if type(value) is int and value > 0:
            return value
        self.problem(location, "must be a positive integer token count")
        return None

    def project(self, value: Any) -> ProjectSettings | None:
        table = self.table(value, "project")
        if table is None:
            return None
        self.keys(table, "project", ("name", "records_branch", "plan", "pack", "pack_rules", "kind", "log"), ("name",))
        name = self.string(table["name"], "project.name", allow_empty=False) if "name" in table else None
        branch: str | None = "main"
        if "records_branch" in table:
            branch = self.string(table["records_branch"], "project.records_branch", allow_empty=False)
        if name is None or branch is None:
            return None
        plans = self.plan_paths(table.get("plan", str(_DEFAULT_PLAN)))
        plan = plans[0] if plans else None
        pack = self.path(table.get("pack", str(_DEFAULT_PACK)), "project.pack")
        pack_rules = self.path(table.get("pack_rules", str(_DEFAULT_PACK_RULES)), "project.pack_rules")
        kind = table.get("kind", "code")
        if kind not in PROJECT_KINDS:
            self.problem("project.kind", "must be code or general")
            return None
        log = self.path(table["log"], "project.log") if "log" in table else None
        if plan is None or pack is None or pack_rules is None or ("log" in table and log is None):
            return None  # each problem is already recorded
        return ProjectSettings(
            name=name,
            records_branch=branch,
            records_branch_explicit="records_branch" in table,
            plan=plan,
            extra_plans=plans[1:],
            pack=pack,
            pack_rules=pack_rules,
            plan_explicit="plan" in table,
            pack_explicit="pack" in table,
            kind=kind,
            log=log,
        )

    def plan_paths(self, value: Any) -> tuple[PurePosixPath, ...]:
        """``[project] plan``: one path, or a non-empty list of distinct paths read in order. Empty on a problem."""
        if not isinstance(value, list):
            path = self.path(value, "project.plan")
            return (path,) if path is not None else ()
        if not value:
            self.problem("project.plan", "must name at least one plan file")
            return ()
        paths = [self.path(item, f"project.plan[{index}]") for index, item in enumerate(value, 1)]
        if any(path is None for path in paths):
            return ()
        found = tuple(path for path in paths if path is not None)
        duplicates = sorted({str(path) for path in found if found.count(path) > 1})
        if duplicates:
            self.problem("project.plan", f"lists {', '.join(duplicates)} more than once")
            return ()
        return found

    def pack_settings(self, value: Any) -> PackSettings:
        table = self.table(value, "pack")
        defaults = PackSettings()
        if table is None:
            return defaults
        self.keys(table, "pack", tuple(PackSettings.__dataclass_fields__))
        values = {}
        for key in ("max_bytes", "recent_commits", "next_tasks", "next_tasks_each", "max_task_chars"):
            item = table.get(key, getattr(defaults, key))
            minimum = 1 if key == "max_bytes" else 0
            if type(item) is not int or item < minimum:
                self.problem(f"pack.{key}", f"must be an integer >= {minimum}")
            else:
                values[key] = item
        for key in ("start_marker", "end_marker"):
            item = self.string(table.get(key, getattr(defaults, key)), f"pack.{key}", allow_empty=False)
            if item is not None:
                values[key] = item
        if values.get("start_marker") == values.get("end_marker") and "start_marker" in values:
            self.problem("pack.end_marker", "must differ from start_marker")
        prefixes = table.get("phase_prefixes", list(defaults.phase_prefixes))
        if not isinstance(prefixes, list) or not prefixes:
            self.problem("pack.phase_prefixes", "must be a non-empty array of strings")
        else:
            for index, item in enumerate(prefixes, 1):
                self.string(item, f"pack.phase_prefixes[{index}]", allow_empty=False)
            values["phase_prefixes"] = tuple(prefixes)
        return PackSettings(**values)

    def teammates(self, value: Any) -> dict[str, Teammate]:
        table = self.table(value, "teammates")
        result = {}
        for key, raw in (table or {}).items():
            location = f"teammates.{key}"
            self.name(key, location)
            item = self.table(raw, location)
            if item is None:
                continue
            self.keys(item, location, _TEAMMATE_KEYS, ("display_name", "maker"))
            values: dict[str, Any] = {}
            for name in ("display_name", "maker", "model", "role", "delivery", "email", "trailer"):
                if name in item:
                    text = self.string(item[name], f"{location}.{name}", allow_empty=False)
                    if text is not None and ("\n" in text or "\r" in text):
                        self.problem(f"{location}.{name}", "must be one line")
                    elif text is not None:
                        values[name] = text
            if "strengths" in item:
                values["strengths"] = self.strings(item["strengths"], f"{location}.strengths")
            if "may_create" in item:
                values["may_create"] = self.patterns(item["may_create"], f"{location}.may_create")
            for name in ("active", "local"):
                if name in item:
                    if isinstance(item[name], bool):
                        values[name] = item[name]
                    else:
                        self.problem(f"{location}.{name}", f"must be true or false, not {_type_name(item[name])}")
            if "log" in item:
                text = self.string(item["log"], f"{location}.log", allow_empty=False)
                if text is not None and not _LOG_NAME.fullmatch(text):
                    self.problem(f"{location}.log", "must be a file name such as builder-sol.md, without a folder")
                elif text is not None:
                    values["log"] = text
            if "display_name" in values and "maker" in values:
                result[key] = Teammate(**values)
        seen: dict[str, str] = {}
        for key, mate in result.items():
            identifier = mate.identifier(key)
            if identifier in seen:
                self.problem(
                    f"teammates.{key}",
                    f"identifier '{identifier}' is also used by teammates.{seen[identifier]}; each must be unique",
                )
            seen.setdefault(identifier, key)
        logs: dict[str, str] = {}
        for key, mate in result.items():
            name = mate.log_file(key).casefold()
            if (mate.log or mate.local) and logs.setdefault(name, key) != key:
                self.problem(f"teammates.{key}.log", f"'{name}' is also the log of teammates.{logs[name]}; set another")
        return result

    def strings(self, value: Any, location: str) -> tuple[str, ...]:
        if not isinstance(value, list):
            self.problem(location, f"must be an array of strings, not {_type_name(value)}")
            return ()
        result = []
        for index, item in enumerate(value, 1):
            text = self.string(item, f"{location}[{index}]", allow_empty=False)
            if text is not None:
                result.append(text)
        return tuple(result)

    def patterns(self, value: Any, location: str) -> tuple[str, ...]:
        result = []
        for index, item in enumerate(self.strings(value, location), 1):
            try:
                result.append(validate_pattern(item))
            except PatternError as exc:
                self.problem(f"{location}[{index}]", f"'{item}' {exc}")
        return tuple(result)

    def folders(self, value: Any) -> dict[str, FolderSpec]:
        table = self.table(value, "folders")
        result: dict[str, FolderSpec] = {}
        for key, raw in (table or {}).items():
            location = f"folders.{key}"
            if self.name(key, location) is None:
                continue
            item = self.table(raw, location)
            if item is None:
                continue
            self.keys(
                item,
                location,
                ("base", "path", "include", "exclude", "max_size", "private", "holds"),
                ("path",),
            )
            count = len(self.issues)
            base = None
            if "base" in item:
                base = self.string(item["base"], f"{location}.base", allow_empty=False)
                if base is not None and base not in FOLDER_BASES:
                    self.problem(f"{location}.base", f"must be one of: {', '.join(FOLDER_BASES)}")
            path = self.string(item.get("path", ""), f"{location}.path", allow_empty=False)
            if path is not None and base is not None:
                try:
                    validate_relative(path)
                except PathError as exc:
                    self.problem(f"{location}.path", f"'{path}' {exc}; with a base it is relative to it")
            elif path is not None and not _ABSOLUTE.match(path):
                self.problem(
                    f"{location}.path",
                    f"'{path}' must be absolute (a drive or '/' path, or '~/') when there is no base",
                )
            include = self.patterns(item["include"], f"{location}.include") if "include" in item else ("**",)
            exclude = self.patterns(item["exclude"], f"{location}.exclude") if "exclude" in item else ()
            if "include" in item and not include:
                self.problem(f"{location}.include", "must not be empty")
            size = DEFAULT_MAX_SIZE
            if "max_size" in item:
                raw_size = item["max_size"]
                parsed = (
                    raw_size
                    if isinstance(raw_size, int) and not isinstance(raw_size, bool)
                    else parse_size(raw_size)
                    if isinstance(raw_size, str)
                    else None
                )
                if parsed is None or parsed <= 0:
                    self.problem(f"{location}.max_size", 'must be a size such as "5 GB" or a number of bytes')
                else:
                    size = parsed
            private = item.get("private", False)
            if not isinstance(private, bool):
                self.problem(f"{location}.private", f"must be true or false, not {_type_name(private)}")
            holds = self.string(item.get("holds", ""), f"{location}.holds")
            if len(self.issues) == count and path is not None:
                result[key] = FolderSpec(
                    name=key,
                    path=path,
                    base=base,
                    include=include,
                    exclude=exclude,
                    max_size=size,
                    private=bool(private),
                    holds=holds or "",
                )
        return result

    def share(self, value: Any) -> tuple[PurePosixPath, ...]:
        table = self.table(value, "share")
        if table is None:
            return ()
        self.keys(table, "share", ("include",), ("include",))
        if "include" not in table:
            return ()
        raw = table["include"]
        if not isinstance(raw, list) or not raw:
            self.problem("share.include", "must be a non-empty array of repository-relative files")
            return ()
        paths = (self.path(item, f"share.include[{index}]") for index, item in enumerate(raw, 1))
        return tuple(path for path in paths if path is not None)

    def checkpoints(self, value: Any) -> str | None:
        table = self.table(value, "checkpoints")
        if table is None:
            return None
        self.keys(table, "checkpoints", ("dir",))
        if "dir" not in table:
            return None
        text = self.string(table["dir"], "checkpoints.dir", allow_empty=False)
        if text is not None and not _ABSOLUTE.match(text):
            self.problem("checkpoints.dir", f"'{text}' must be absolute (a drive or '/' path, or '~/')")
            return None
        return text

    def agents(self, value: Any, teammates: dict[str, Teammate]) -> AgentsSettings | None:
        table = self.table(value, "agents")
        if table is None:
            return None
        self.keys(table, "agents", tuple(AgentsSettings.__dataclass_fields__))
        values: dict[str, Any] = {}
        if "lead" in table:
            lead = self.string(table["lead"], "agents.lead", allow_empty=False)
            if lead is not None:
                found = next((m for k, m in teammates.items() if m.identifier(k) == lead), None)
                if found is None:
                    known = ", ".join(m.identifier(k) for k, m in teammates.items()) or "none configured"
                    self.problem("agents.lead", f"'{lead}' is not a teammate identifier (known: {known})")
                elif not found.active:
                    self.problem("agents.lead", f"'{lead}' is marked active = false; the lead must be active")
                else:
                    values["lead"] = lead
        for name in ("agreement", "log"):
            if name in table:
                path = self.path(table[name], f"agents.{name}")
                if path is not None:
                    values[name] = path
        if "entry_files" in table:
            entries = []
            for index, item in enumerate(self.strings(table["entry_files"], "agents.entry_files"), 1):
                path = self.path(item, f"agents.entry_files[{index}]")
                if path is not None:
                    entries.append(path)
            values["entry_files"] = tuple(entries)
            values["entry_files_explicit"] = True
        for name in ("records", "never_create"):
            if name in table:
                values[name] = self.patterns(table[name], f"agents.{name}")
        if "checks" in table:
            values["checks"] = self.strings(table["checks"], "agents.checks")
        if "guard" in table:
            if table["guard"] in ("on", "off"):
                values["guard"] = table["guard"]
            else:
                self.problem("agents.guard", 'must be "on" or "off"')
        return AgentsSettings(**values)

    def profile(self, name: str, value: Any) -> RunProfile | None:
        location = _join("run", name)
        valid_name = _NAME.match(name) is not None
        if not valid_name:
            self.problem(location, f"'{name}' is not a valid profile name; {_NAME_RULE}")
        table = self.table(value, location)
        if table is None:
            return None
        self.keys(
            table,
            location,
            ("description", "requires", "hint", "tabs", "variants", "setup", "setup_on_worktree", "env"),
            ("tabs",),
        )
        env = table.get("env")
        if env is not None:
            from sk8r.appenv import validate

            for issue in validate(env):
                self.problem(location + ".env", issue)
        worktree = table.get("setup_on_worktree", False)
        if not isinstance(worktree, bool):
            self.problem(location + ".setup_on_worktree", "must be a boolean")
        ok = valid_name

        description = self.string(table.get("description", ""), _join(location, "description"))
        hint = self.string(table.get("hint", ""), _join(location, "hint"))
        ok = ok and description is not None and hint is not None

        requires: list[PurePosixPath] = []
        if "requires" in table:
            raw = table["requires"]
            if not isinstance(raw, list):
                self.problem(_join(location, "requires"), f"must be an array of paths, not {_type_name(raw)}")
                ok = False
            else:
                for index, item in enumerate(raw, start=1):
                    path = self.path(item, f"{location}.requires[{index}]")
                    if path is None:
                        ok = False
                    else:
                        requires.append(path)

        tabs = self.tabs(table["tabs"], _join(location, "tabs")) if "tabs" in table else None
        ok = ok and tabs is not None

        variants: dict[str, Variant] = {}
        if "variants" in table:
            titles = [tab.title for tab in tabs] if tabs is not None else None
            parsed = self.variants(table["variants"], _join(location, "variants"), titles)
            if parsed is None:
                ok = False
            else:
                variants = parsed

        if not ok or tabs is None or description is None or hint is None:
            return None
        return RunProfile(
            name=name,
            description=description,
            requires=tuple(requires),
            hint=hint,
            tabs=tabs,
            variants=variants,
            setup_on_worktree=worktree,
            env=env,
            setup=self.setup_entries(table.get("setup", []), _join(location, "setup")),
        )

    def setup_entries(self, value: Any, location: str) -> tuple[Setup, ...]:
        if not isinstance(value, list):
            self.problem(location, "must be an array of setup tables")
            return ()
        result = []
        for index, item in enumerate(value, 1):
            where = f"{location}[{index}]"
            table = self.table(item, where)
            if table is None:
                continue
            self.keys(
                table,
                where,
                ("description", "dir", "commands", "ready", "inputs", "sqlite_database"),
                ("description", "commands"),
            )
            description = self.string(table.get("description"), where + ".description", allow_empty=False)
            directory = self.path(table.get("dir", "."), where + ".dir")
            commands = self.commands(table.get("commands"), where + ".commands")
            ready = []
            raw = table.get("ready", [])
            if not isinstance(raw, list):
                self.problem(where + ".ready", "must be an array of paths")
            else:
                for number, path in enumerate(raw, 1):
                    parsed = self.path(path, f"{where}.ready[{number}]")
                    if parsed is not None:
                        ready.append(parsed)
            if description is not None and directory is not None and commands is not None:
                inputs = []
                raw_inputs = table.get("inputs", [])
                if not isinstance(raw_inputs, list):
                    self.problem(where + ".inputs", "must be an array of paths")
                else:
                    for number, path in enumerate(raw_inputs, 1):
                        parsed = self.path(path, f"{where}.inputs[{number}]")
                        if parsed is not None:
                            inputs.append(parsed)
                sqlite_database = None
                if "sqlite_database" in table:
                    from sk8r.django_db import MIGRATE

                    sqlite_database = self.path(table["sqlite_database"], where + ".sqlite_database")
                    if sqlite_database is not None and (
                        not sqlite_database.is_relative_to(directory)
                        or sqlite_database == directory
                        or ".git" in sqlite_database.parts
                    ):
                        self.problem(where + ".sqlite_database", "must be a file path inside the setup folder")
                    prefixes = (("python",), ("{venv_python}",), ("uv", "run", "python"), ("poetry", "run", "python"))
                    if len(commands) != 1 or commands[0][-3:] != MIGRATE or commands[0][:-3] not in prefixes:
                        self.problem(
                            where + ".commands", "SQLite setup must be one Python manage.py migrate --noinput command"
                        )
                result.append(Setup(description, directory, commands, tuple(ready), tuple(inputs), sqlite_database))
        return tuple(result)

    def tabs(self, value: Any, location: str) -> tuple[Tab, ...] | None:
        if not isinstance(value, list) or not value:
            self.problem(location, f"must contain at least one [[{location}]] table")
            return None
        result: list[Tab] = []
        seen: set[str] = set()
        for index, item in enumerate(value, start=1):
            where = f"{location}[{index}]"
            table = self.table(item, where)
            if table is None:
                continue
            self.keys(
                table,
                where,
                ("title", "dir", "commands", "preview_url", "check_url", "check_timeout"),
                ("title", "commands"),
            )
            title = self.string(table["title"], _join(where, "title"), allow_empty=False) if "title" in table else None
            if title is not None and title in seen:
                self.problem(_join(where, "title"), f"duplicate tab title '{title}'")
                title = None
            if title is not None:
                seen.add(title)
            preview = table.get("preview_url")
            if preview is not None and (not isinstance(preview, str) or not re.match(r"^https?://[^/\s]+", preview)):
                self.problem(where + ".preview_url", "must be an http:// or https:// URL")
            check = table.get("check_url")
            if check is not None:
                from urllib.parse import urlsplit

                try:
                    url = urlsplit(check)
                    if (
                        url.scheme not in ("http", "https")
                        or not url.hostname
                        or url.username is not None
                        or url.password is not None
                    ):
                        raise ValueError
                    _ = url.port
                except (TypeError, ValueError, AttributeError):
                    self.problem(where + ".check_url", "must be an http:// or https:// URL without credentials")
                else:
                    if not is_loopback_url(check):
                        self.problem(where + ".check_url", "must point at this machine: localhost, 127.0.0.1 or [::1]")
            timeout = table.get("check_timeout", 60)
            import math

            if (
                isinstance(timeout, bool)
                or not isinstance(timeout, (int, float))
                or not math.isfinite(timeout)
                or timeout <= 0
            ):
                self.problem(where + ".check_timeout", "must be a finite positive number of seconds")
            directory = self.path(table.get("dir", "."), _join(where, "dir"))
            commands = self.commands(table["commands"], _join(where, "commands")) if "commands" in table else None
            if title is not None and directory is not None and commands is not None:
                result.append(
                    Tab(
                        title=title,
                        dir=directory,
                        commands=commands,
                        preview_url=preview,
                        check_url=check,
                        check_timeout=timeout,
                    )
                )
        return tuple(result) if len(result) == len(value) else None

    def variants(self, value: Any, location: str, titles: list[str] | None) -> dict[str, Variant] | None:
        table = self.table(value, location)
        if table is None:
            return None
        result: dict[str, Variant] = {}
        ok = True
        for name, item in table.items():
            where = _join(location, name)
            if not _NAME.match(name):
                self.problem(where, f"'{name}' is not a valid variant name; {_NAME_RULE}")
                ok = False
            variant_table = self.table(item, where)
            if variant_table is None:
                ok = False
                continue
            self.keys(variant_table, where, ("description", "replace"), ("replace",))
            description = self.string(variant_table.get("description", ""), _join(where, "description"))
            replace = (
                self.replace(variant_table["replace"], _join(where, "replace"), titles)
                if "replace" in variant_table
                else None
            )
            if description is None or replace is None or not _NAME.match(name):
                ok = False
                continue
            result[name] = Variant(name=name, description=description, replace=replace)
        return result if ok else None

    def replace(self, value: Any, location: str, titles: list[str] | None) -> dict[str, Commands] | None:
        table = self.table(value, location)
        if table is None:
            return None
        if not table:
            self.problem(location, "must replace the commands of at least one tab")
            return None
        result: dict[str, Commands] = {}
        ok = True
        for title, commands_value in table.items():
            where = _join(location, title)
            if titles is not None and title not in titles:
                self.problem(where, f"no tab titled '{title}' in this profile (tabs: {', '.join(titles)})")
                ok = False
                continue
            commands = self.commands(commands_value, where)
            if commands is None:
                ok = False
                continue
            result[title] = commands
        return result if ok else None


def is_loopback_url(url: str | None) -> bool:
    """Recognize safe HTTP check targets without resolving names or connecting."""
    if not url:
        return False
    from ipaddress import ip_address
    from urllib.parse import urlsplit

    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        _ = parsed.port
        if (
            parsed.scheme not in ("http", "https")
            or not host
            or parsed.username is not None
            or parsed.password is not None
        ):
            return False
        if host.lower() in ("localhost", "localhost."):
            return True
        address = ip_address(host)
        return address.is_loopback and "%" not in host
    except ValueError:
        return False
