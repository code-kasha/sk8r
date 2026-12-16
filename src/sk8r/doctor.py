"""Read-only readiness checks and stable version-one findings.

Codes are defined at each finding below. Git 2.15 is the supported floor: the
existing status command needs --no-optional-locks, introduced in Git 2.15.
Only Git is executed here. Repository checks read files, including packed refs and linked-worktree commondir,
and look for sk8r.toml in the records branch's tree when needed. Object integrity is not verified.
PATH identity uses the invoked launcher or its directory beside this interpreter as evidence;
it cannot authenticate a wrapper's contents. Missing or different PATH entries
are advisory because the running installation is already usable.

Stable codes: python-ready/python-too-old, sk8r-version, sk8r-not-on-path,
sk8r-other-installation/sk8r-path-ready, git-missing/git-version-invalid/git-ready,
repository-invalid/repository-no-commit/repository-ready/repository-unverified, config-missing/config-invalid/config-ready,
records-branch-missing, records-config-missing, plan-missing/pack-missing, launcher-fallback/launcher-ready,
requires-missing/dir-missing/program-missing/profile-ready, setup-needed, python-deps-unmanaged, python-requirements-uwsgi,
django-database-manual, django-database-changed, t3-file-stale/t3-file-invalid, t3-leftovers, preset-drift/preset-invalid,
agents-lead-missing, claim-branch-missing, agents-block-stale, entry-file-missing,
project-general, log-missing, general-run-profiles,
context-hook-missing (info), context-hook-outdated/context-hook-unverified (warn), context-hook-ready (ok),
folder-missing (warn), checkpoints-invalid (block), backup-missing (block), backup-stale (warn), backup-ready:
with [folders], the backup gate (D39), checking checkpoints by size (sk8r checkpoint guard hashes every file).
A general project ([project] kind = "general", Phase 8) ends after the records checks: project-general (ok),
log-missing and general-run-profiles (warn); no trust, launcher, profile or T3 checks.
env-missing warns in doctor and blocks start for absent/empty defaulted or explicitly required keys.
env-unset warns in both for absent/empty example-only keys without defaults.
The two t3-file codes warn; a missing t3.json has no finding.
t3-leftovers warns about sk8r buttons left in T3's settings and old sk8r backups beside them.
preset-drift warns when a profile added from a project preset (.sk8r/presets) no longer matches it.
The agents codes appear only with an [agents] table and warn: agents-lead-missing when it names no lead,
claim-branch-missing for an open task whose branch field names no local branch (read like sk8r status, which
runs Git; a reftable repository is not checked), agents-block-stale on the records branch when the agreement
block is missing or differs from sk8r.toml, entry-file-missing for an entry file without its pointer block.
The records-branch-missing, records-config-missing, missing-document, launcher-fallback and repository-unverified codes warn;
failed prerequisites block. The records branch is needed only for status and the context pack.
Missing ready paths or absent/stale setup records produce setup-needed warnings; start adds tab-specific blocks. Reftable refs cannot be verified and warn for
both HEAD and the records branch. Environment-overridden Git locations are not
interpreted by this file-based diagnostic.
"""

import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from sk8r import __version__
from sk8r.config import CONTEXT_TOOLS, Config, ConfigError, load_config
from sk8r.context_install import hook_status
from sk8r.django_db import MIGRATE, local_database
from sk8r.git import GitError, run_git
from sk8r.launchers import select_launcher
from sk8r.paths import PathError, resolve_inside
from sk8r.programs import PYTHON_MISSING, program_name, python_install_hint, which
from sk8r.records import (
    FIRST_COMMIT_FIX,
    NO_COMMITS,
    RecordsBranchError,
    missing_records_config,
    missing_records_config_fix,
    resolve_records_branch,
)
from sk8r.requirements import uwsgi_requirements
from sk8r.safewrite import SafeWriteError
from sk8r.start import build_plan


@dataclass(frozen=True)
class Fix:
    """An actionable hint; commands are suggestions and are never executed."""

    text: str
    command: tuple[str, ...] | None = None
    dir: str | None = None


@dataclass(frozen=True)
class Finding:
    """One stable readiness result."""

    code: str
    level: str
    subject: str
    message: str
    fix: Fix


@dataclass(frozen=True)
class Report:
    """Ordered findings and their versioned wire representation."""

    findings: tuple[Finding, ...]

    @property
    def ready(self) -> bool:
        """Whether no check blocks launching."""
        return all(f.level != "block" for f in self.findings)

    def data(self) -> dict[str, object]:
        """Return JSON-ready version-one data."""
        return {"doctor_version": 1, "ready": self.ready, "findings": [asdict(f) for f in self.findings]}

    def describe(self, *, summary: bool = False) -> str:
        """Group findings by subject, with a problems-first summary for doctor."""
        if not summary:
            return self._describe_groups(self.findings)

        by_level = {
            level: tuple(f for f in self.findings if f.level == level) for level in ("block", "warn", "info", "ok")
        }
        counts = [f"{len(by_level['ok'])} ok"]
        for level, label in (("warn", "warning"), ("block", "block")):
            count = len(by_level[level])
            if count:
                counts.append(f"{count} {label}{'s' if count != 1 else ''}")

        sections = [", ".join(counts)]
        sections.extend(self._describe_groups(group) for group in by_level.values() if group)
        return "\n\n".join(sections)

    @staticmethod
    def _describe_groups(findings: tuple[Finding, ...]) -> str:
        subjects: dict[str, list[Finding]] = {}
        for finding in findings:
            subjects.setdefault(finding.subject, []).append(finding)
        lines = []
        for subject, group in subjects.items():
            lines.append(subject + ":")
            for f in sorted(group, key=lambda f: {"block": 0, "warn": 1, "info": 2, "ok": 3}[f.level]):
                lines.append(f"  {f.level} [{f.code}] {f.message}")
                if f.level in ("block", "warn"):
                    lines.append(f"    Fix: {f.fix.text}")
        return "\n".join(lines)


def repository(start: Path) -> tuple[Path, Path, Path]:
    """Locate a working tree without starting Git."""
    start = start.resolve()
    if not start.is_dir():
        raise ValueError(f"not a folder: {start}")
    for root in (start, *start.parents):
        marker = root / ".git"
        if marker.is_dir():
            gitdir = marker
        elif marker.is_file():
            value = marker.read_text(encoding="utf-8").strip()
            if not value.startswith("gitdir: "):
                raise ValueError("invalid .git file")
            gitdir = (root / value[8:]).resolve()
        else:
            continue
        common = gitdir / "commondir"
        shared = (gitdir / common.read_text(encoding="utf-8").strip()).resolve() if common.is_file() else gitdir
        if not (gitdir / "HEAD").is_file():
            raise ValueError("repository HEAD is missing")
        return root, gitdir, shared
    raise ValueError(f"not inside a Git repository: {start}")


def ref_value(shared: Path, name: str) -> str | None:
    """Read a loose or packed ref, refusing paths outside Git metadata."""
    if not name.startswith("refs/") or ".." in name.split("/") or "\\" in name:
        return None
    target = shared / name
    if target.is_file():
        return target.read_text(encoding="utf-8").strip()
    packed = shared / "packed-refs"
    if packed.is_file():
        for line in packed.read_text(encoding="utf-8").splitlines():
            fields = line.split(" ")
            if len(fields) == 2 and fields[1] == name:
                return fields[0]
    return None


def path_program_resolved(root: Path, candidate: Path, platform: str, pathext: str | None) -> Path | None:
    """Check a program path, including Windows extensions, within the repository."""
    candidates = [candidate]
    if platform == "win32" and not candidate.is_file():
        extensions = (pathext if pathext is not None else ".COM;.EXE;.BAT;.CMD").split(";")
        candidates.extend(Path(str(candidate) + ext) for ext in extensions if ext)
    for path in candidates:
        resolved = path.resolve()
        if resolved.is_relative_to(root) and resolved.is_file() and os.access(resolved, os.X_OK):
            return resolved
    return None


def path_program_available(root: Path, candidate: Path, platform: str, pathext: str | None) -> bool:
    """Check whether a repository program path resolves."""
    return path_program_resolved(root, candidate, platform, pathext) is not None


def resolve_program(root: Path, folder: Path, program: str) -> Path | None:
    """Resolve PATH names or repository-contained paths to an absolute program."""
    program = program_name(folder, program)
    if Path(program).is_absolute():
        # Preserve a venv interpreter symlink: resolving it loses pyvenv.cfg discovery.
        candidate = Path(program).absolute()
        return candidate if candidate.is_file() and os.access(candidate, os.X_OK) else None
    if "/" in program or "\\" in program:
        return path_program_resolved(root, folder / program, sys.platform, os.environ.get("PATHEXT"))
    found = which(program)
    return Path(found).resolve() if found else None


def profile_findings(
    config: Config, profile: str, variant: str | None = None, *, tab_titles: set[str] | None = None
) -> list[Finding]:
    """Check selected commands and paths without executing project tools."""
    plan = build_plan(config, profile, variant)
    root = config.source.parent
    subject = "profile:" + profile
    result = []
    selected = config.run[profile]
    if selected.env is not None:
        from sk8r.appenv import inspect

        try:
            _, _, missing, covered = inspect(root, selected.env)
            required = selected.env.get("required", [])
            unset = [key for key in missing if key not in covered and key not in required]
            missing = [key for key in missing if key not in unset]
            filename = selected.env.get("file", ".env")
            if unset:
                result.append(
                    Finding(
                        "env-unset",
                        "warn",
                        subject,
                        "not set: " + ", ".join(unset) + f"; set them in {filename} if the app needs them",
                        Fix(f"Set optional keys in {filename} if the app needs them.", dir=str(root)),
                    )
                )
            if missing:
                filename = selected.env.get("file", ".env")
                fix = (
                    Fix(f"Run sk8r setup {profile}.", ("sk8r", "setup", profile), str(root))
                    if missing == covered
                    else Fix("; ".join(f"set {key} in {filename}" for key in missing), dir=str(root))
                )
                result.append(
                    Finding("env-missing", "warn", subject, "Missing or empty app settings: " + ", ".join(missing), fix)
                )
        except (OSError, ValueError, SafeWriteError):
            result.append(
                Finding(
                    "env-missing",
                    "warn",
                    subject,
                    "Cannot safely read app settings.",
                    Fix("Check env file paths and UTF-8 encoding.", dir=str(root)),
                )
            )
    for path in selected.requires:
        try:
            exists = resolve_inside(root, path).exists()
            message = f"requires {str(path)!r}"
        except (PathError, OSError) as exc:
            exists, message = False, str(exc)
        if not exists:
            result.append(
                Finding(
                    "requires-missing",
                    "block",
                    subject,
                    message,
                    Fix(selected.hint or f"Restore required path {path}.", dir=str(root)),
                )
            )
    for tab in plan.tabs:
        if tab_titles is not None and tab.title not in tab_titles:
            continue
        try:
            folder = resolve_inside(root, tab.relative_dir)
            valid = folder.is_dir()
            detail = f"tab {tab.title!r} dir {str(tab.relative_dir)!r}"
        except (PathError, OSError) as exc:
            folder, valid, detail = tab.folder, False, str(exc)
        if not valid:
            result.append(
                Finding("dir-missing", "block", subject, detail, Fix("Restore a folder inside the repository."))
            )
        for command in tab.commands:
            program = command[0]
            found = resolve_program(root, folder, program)
            if not found:
                python_hint = python_install_hint(program)
                result.append(
                    Finding(
                        "program-missing",
                        "block",
                        subject,
                        f"tab {tab.title!r}: " + (PYTHON_MISSING if python_hint else f"{program!r} unavailable"),
                        Fix(
                            f"Run sk8r setup {profile} after reviewing its commands.",
                            ("sk8r", "setup", profile),
                            str(root),
                        )
                        if program == program_name(folder, "{venv_python}") and selected.setup
                        else Fix(
                            python_hint or f"Install {program} or correct its path for this terminal.", dir=str(folder)
                        ),
                    )
                )
    from sk8r.setup_records import needed

    for index, entry in enumerate(selected.setup):
        folder = root.joinpath(*entry.dir.parts)
        if entry.sqlite_database is not None:
            try:
                database = local_database(resolve_inside(root, entry.dir))
            except (OSError, PathError):
                database = None
            if database is None or database.path != root / entry.sqlite_database:
                result.append(
                    Finding(
                        "django-database-changed",
                        "block",
                        subject,
                        f"Django settings no longer confirm the approved local SQLite file {entry.sqlite_database}.",
                        Fix(
                            "Review or replace the Django profile. For a database you manage, set it up and then run "
                            "manage.py migrate with the project's Python.",
                            dir=str(folder),
                        ),
                    )
                )
                continue
        if sys.platform == "win32":
            for name, source in uwsgi_requirements(root, folder, entry.commands):
                result.append(
                    Finding(
                        "python-requirements-uwsgi",
                        "warn",
                        subject,
                        f"{name!r} selects uWSGI from {source.as_posix()!r}. Its native build can fail on Windows.",
                        Fix(
                            "Choose a development file with --set python=venv --set requirements=<file> when applying "
                            "the Django preset. For an existing profile, review replacing it or update its pip -r "
                            "argument and setup inputs in sk8r.toml.",
                            dir=str(folder),
                        ),
                    )
                )
        reason = needed(root, profile, index, entry)
        if reason:
            applies = tab_titles is None or any(
                tab.title in tab_titles and tab.relative_dir.is_relative_to(entry.dir) for tab in plan.tabs
            )
            if (
                applies
                and any(command[0] == "python" for command in entry.commands)
                and not resolve_program(root, folder, "python")
                and (python_hint := python_install_hint("python"))
            ):
                result.append(
                    Finding(
                        "program-missing",
                        "block",
                        subject,
                        f"setup {entry.description!r}: {PYTHON_MISSING}",
                        Fix(python_hint, dir=str(folder)),
                    )
                )
            result.append(
                Finding(
                    "setup-needed",
                    "warn",
                    subject,
                    f"{entry.description}: {reason}",
                    Fix(
                        f"Run sk8r setup {profile} after reviewing its commands.", ("sk8r", "setup", profile), str(root)
                    ),
                )
            )
    for tab in selected.tabs:
        django = next((c for c in tab.commands if "manage.py" in c and "runserver" in c), None)
        if (
            django is not None
            and (tab_titles is None or tab.title in tab_titles)
            and not any(entry.sqlite_database is not None and entry.dir == tab.dir for entry in selected.setup)
        ):
            folder = root.joinpath(*tab.dir.parts)
            prefix = tuple(program_name(folder, arg) for arg in django[: django.index("manage.py")])
            result.append(
                Finding(
                    "django-database-manual",
                    "warn",
                    subject,
                    f"{tab.title}: no automatic SQLite migration is configured. Prepare the Django database before starting.",
                    Fix(
                        "After the database is set up, run the migration command below.",
                        (*prefix, *MIGRATE),
                        str(folder),
                    ),
                )
            )
        manifests = [
            str(tab.dir / f)
            for f in ("requirements.txt", "pyproject.toml", "poetry.lock", "uv.lock")
            if resolve_inside(root, tab.dir / f).is_file()
        ]
        if (
            manifests
            and any(c[0] == "python" for c in tab.commands)
            and not any(
                tab.dir.is_relative_to(e.dir)
                and e.sqlite_database is None
                and any("python" in arg.lower() or arg in ("uv", "poetry") for c in e.commands for arg in c)
                for e in selected.setup
            )
        ):
            preset = "django-vite" if (root / "frontend/package.json").exists() else "django"
            command = ("sk8r", "init", "--preset", preset, "--set", "python=venv", "--replace", profile)
            result.append(
                Finding(
                    "python-deps-unmanaged",
                    "warn",
                    subject,
                    f"{tab.title}: bare Python leaves dependencies unmanaged ({', '.join(manifests)}).",
                    Fix("Review a managed Python configuration with --replace.", command, str(root)),
                )
            )
    if not result:
        result.append(
            Finding(
                "profile-ready", "ok", subject, "Paths and command programs are available.", Fix("No action needed.")
            )
        )
    return result


def same_installation(executable: str) -> bool:
    """Recognize PATH launchers, including uv tool launchers and Windows suffixes."""
    target = Path(executable).resolve()
    invoked = Path(sys.argv[0]).resolve()
    if invoked == target or (sys.platform == "win32" and invoked.with_suffix(".exe") == target):
        return True
    return target.parent == Path(sys.executable).resolve().parent


def blocks_registration(finding: Finding) -> bool:
    """A block that stops buttons; a program that ``sk8r setup`` installs does not."""
    return finding.level == "block" and not (
        finding.code == "program-missing" and finding.fix.command and finding.fix.command[:2] == ("sk8r", "setup")
    )


def registration_scope(
    config: Config, findings: tuple[Finding, ...] | list[Finding]
) -> tuple[Config | None, tuple[str, ...]]:
    """The configuration whose T3 buttons can be written, and the profiles left out.

    A block in one profile leaves out only that profile's buttons (G2). A block outside every
    profile, or in all of them, leaves nothing to write (``None``).
    """
    blocking = [f for f in findings if blocks_registration(f)]
    if any(not f.subject.startswith("profile:") for f in blocking):
        return None, ()
    skipped = tuple(name for name in config.run if "profile:" + name in {f.subject for f in blocking})
    if skipped and len(skipped) == len(config.run):
        return None, skipped
    return replace(config, run={n: p for n, p in config.run.items() if n not in skipped}), skipped


def agents_findings(root: Path, shared: Path, reftable: bool, config: Config, add: Callable[..., None]) -> None:
    """Add the agents kit's findings (Step 4.2); called only when ``[agents]`` exists."""
    from sk8r.agreement import block_state

    for code, message in block_state(root, config):
        if code == "master-stale":
            fix = "Rerun sk8r pack init to update the instructions."
            add(code, "warn", "team", message, fix, ("sk8r", "pack", "init", "--dry-run"))
            continue
        add(
            code,
            "warn",
            "team",
            message,
            "Run sk8r team refresh." if code == "agents-block-stale" else "Run sk8r team init to add the pointer.",
            ("sk8r", "team", "refresh") if code == "agents-block-stale" else ("sk8r", "team", "init", "--dry-run"),
        )
    if config.agents is not None and config.agents.lead is None:
        add(
            "agents-lead-missing",
            "warn",
            "team",
            "[agents] names no lead, so no teammate owns the records.",
            "Set [agents] lead to a teammate identifier in sk8r.toml.",
        )
    if reftable:
        return
    from sk8r.git import GitError
    from sk8r.plan import parse_plan
    from sk8r.status import gather_snapshot

    try:
        snapshot = gather_snapshot(root)
    except (GitError, ConfigError, OSError, ValueError):
        return  # status reports these problems itself
    for task in parse_plan(snapshot.plan_text, snapshot.config).tasks:
        branch = task.field("branch")
        if branch and not task.completed and not ref_value(shared, "refs/heads/" + branch):
            add(
                "claim-branch-missing",
                "warn",
                "team",
                f"L{task.line} claims branch {branch!r}, which does not exist locally.",
                f"Start the step with sk8r step new {branch} --from <base>, or remove the claim from the plan.",
                ("sk8r", "step", "new", branch, "--from", "<base>", "--dry-run"),
            )


def folder_findings(root: Path, config: Config, add: Callable[..., None]) -> None:
    """The declared folders and the backup gate (D39), for any project with ``[folders]``."""
    if not config.folders:
        return
    from sk8r.checkpoint import CheckpointError, protection, resolve_folders

    try:
        for folder in resolve_folders(root, config):
            if folder.problem:
                add(
                    "folder-missing",
                    "warn",
                    "folders",
                    f"{folder.spec.name}: {folder.problem}",
                    "Fix the folder's path in sk8r.toml, or set this machine's path in your defaults.toml.",
                )
        state = protection(root, config, quick=True)
    except (CheckpointError, ValueError, OSError) as exc:
        add("checkpoints-invalid", "block", "folders", str(exc), "Fix [checkpoints] dir or the folders' paths.")
        return
    if not state.protected:
        add(
            "backup-missing",
            "block",
            "folders",
            state.line(),
            "Close the programs that use these folders, then make a checkpoint; change nothing in them before.",
            ("sk8r", "checkpoint", "save", "baseline", "--dry-run"),
        )
    elif not state.current:
        add(
            "backup-stale",
            "warn",
            "folders",
            state.line(),
            "Save a new checkpoint before changing these folders.",
            ("sk8r", "checkpoint", "save", "<label>", "--dry-run"),
        )
    else:
        add("backup-ready", "ok", "folders", state.line(), "No action needed.")


def general_findings(root: Path, config: Config, add: Callable[..., None]) -> None:
    """A general project (Phase 8): its log, and no run kit, launcher or T3 checks."""
    log = config.project.log
    if log is not None:
        try:
            present = resolve_inside(root, log).is_file()
        except (PathError, OSError):
            present = False
        if not present:
            add("log-missing", "warn", "repository", str(log), "Restore the configured log, or remove [project] log.")
    if config.run:
        add(
            "general-run-profiles",
            "warn",
            "repository",
            f"A general project has run profiles ({', '.join(config.run)}); doctor does not check them.",
            "Remove the run profiles, or remove [project] kind to check them as a code project.",
        )
    add(
        "project-general",
        "ok",
        "repository",
        "A general project: the briefing, plan and log; no run profiles, launcher or editor buttons.",
        "No action needed.",
    )


def diagnose(
    project: Path, profile: str | None = None, variant: str | None = None, *, config_override: Config | None = None
) -> Report:
    """Check installation, repository, terminal and selected profiles in order."""
    findings: list[Finding] = []

    def add(
        code: str, level: str, subject: str, message: str, fix: str, command: tuple[str, ...] | None = None
    ) -> None:
        findings.append(Finding(code, level, subject, message, Fix(fix, command)))

    add(
        "python-ready" if sys.version_info >= (3, 11) else "python-too-old",
        "ok" if sys.version_info >= (3, 11) else "block",
        "sk8r",
        sys.version.split()[0],
        "Use Python 3.11 or later.",
    )
    add("sk8r-version", "ok", "sk8r", __version__, "No action needed.")
    executable = which("sk8r")
    if not executable:
        add(
            "sk8r-not-on-path",
            "warn",
            "sk8r",
            "sk8r is absent from PATH.",
            "Expose the tool directory on PATH.",
            ("uv", "tool", "update-shell"),
        )
    elif not same_installation(executable):
        add(
            "sk8r-other-installation",
            "warn",
            "sk8r",
            f"PATH selects {executable}.",
            "Install sk8r with the intended interpreter.",
            ("uv", "tool", "install", "sk8r"),
        )
    else:
        add("sk8r-path-ready", "ok", "sk8r", executable, "No action needed.")
    git = which("git")
    if not git:
        add("git-missing", "block", "sk8r", "Git is absent from PATH.", "Install Git 2.15 or later.")
    else:
        try:
            output = subprocess.run(
                [git, "-c", "core.fsmonitor=false", "--version"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=10,
            )
            match = re.search(r"git version (\d+)\.(\d+)", output.stdout)
            valid = output.returncode == 0 and match is not None and tuple(map(int, match.groups())) >= (2, 15)
            add(
                "git-ready" if valid else "git-version-invalid",
                "ok" if valid else "block",
                "sk8r",
                output.stdout.strip() or output.stderr.strip(),
                "Use Git 2.15 or later.",
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            add("git-version-invalid", "block", "sk8r", str(exc), "Repair the Git installation.")
    try:
        root, gitdir, shared = repository(project)
        head = (gitdir / "HEAD").read_text(encoding="utf-8").strip()
        oid = ref_value(shared, head[5:]) if head.startswith("ref: ") else head
        committed = bool(oid and re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", oid))
        unborn = head.startswith("ref: refs/heads/") and oid is None
        reftable = (shared / "reftable").is_dir()
        if reftable:
            add(
                "repository-unverified",
                "warn",
                "repository",
                "Reftable storage prevents file-based verification of HEAD and the records branch.",
                "Verify the current commit and records branch with Git.",
            )
        else:
            add(
                "repository-ready" if committed else "repository-no-commit",
                "ok" if committed else "block",
                "repository",
                NO_COMMITS if unborn else str(root),
                FIRST_COMMIT_FIX if unborn else "Create the repository's first commit.",
            )
    except (OSError, ValueError) as exc:
        add("repository-invalid", "block", "repository", str(exc), "Select a Git working tree with --project.")
        return Report(tuple(findings))
    if config_override is None and not (root / "sk8r.toml").exists() and not (root / "sk8r.toml").is_symlink():
        add(
            "config-missing",
            "warn",
            "repository",
            "sk8r.toml is missing.",
            "Run sk8r run to identify a code project, or sk8r pack init --general for any other project.",
            ("sk8r", "run", "--dry-run"),
        )
        return Report(tuple(findings))
    try:
        config = config_override or load_config(root)
    except ConfigError as exc:
        add(
            "config-invalid",
            "block",
            "repository",
            exc.describe(),
            "Create or correct sk8r.toml; inspect sk8r presets list.",
        )
        return Report(tuple(findings))
    add("config-ready", "ok", "repository", str(config.source), "No action needed.")
    for tool in CONTEXT_TOOLS:
        name = {"claude": "Claude Code", "codex": "Codex", "agy": "Antigravity"}[tool]
        command = ("sk8r", "context", "install", tool, "--dry-run")
        preview = f"Run `{' '.join(command)}` to preview the change."
        try:
            status = hook_status(root, tool)
        except (OSError, ValueError, RecursionError, SafeWriteError):
            add("context-hook-unverified", "warn", name, "Could not verify the chat length hook.", preview, command)
            continue
        if status == "missing":
            add(
                "context-hook-missing",
                "info",
                name,
                f"The optional chat length hook is missing. {preview}",
                preview,
                command,
            )
        elif status == "outdated":
            add(
                "context-hook-outdated",
                "warn",
                name,
                "The chat length hook uses an older definition.",
                preview,
                command,
            )
        else:
            add("context-hook-ready", "ok", name, "The chat length hook is current.", "No action needed.")
    try:
        records = resolve_records_branch(root, config.project)
    except RecordsBranchError as exc:
        records = ""
        add("records-branch-detached", "warn", "repository", str(exc), "Set [project] records_branch.")
    on_records = head == f"ref: refs/heads/{records}"
    if records and not reftable and not (unborn and on_records) and not ref_value(shared, "refs/heads/" + records):
        add(
            "records-branch-missing",
            "warn",
            "repository",
            records,
            "Restore the local records branch.",
        )
    elif records and git and not on_records and (root / "sk8r.toml").is_file():
        try:
            recorded = run_git(["ls-tree", "--name-only", f"refs/heads/{records}", "--", "sk8r.toml"], root)
        except GitError:
            recorded = None  # A failed lookup cannot establish that the file is missing.
        if recorded == "":
            add(
                "records-config-missing",
                "warn",
                "repository",
                missing_records_config(records),
                missing_records_config_fix(records),
            )
    if (root / "AGENTS.md").is_file() and not (root / "CLAUDE.md").is_file():
        for parent in root.parents:
            claude = parent / "CLAUDE.md"
            if claude.is_file():
                add(
                    "claude-parent-entry",
                    "warn",
                    "repository",
                    f"{claude} can hide this project's AGENTS.md from Claude Code.",
                    "Add @AGENTS.md to that CLAUDE.md or remove it.",
                )
                break
    if config.agents is not None:
        agents_findings(root, shared, reftable, config, add)
    if len(config.project.plans) > 1:
        for path in config.project.plans:
            try:
                present = resolve_inside(root, path).is_file()
            except (PathError, OSError):
                present = False
            if not present:
                add(
                    "plan-file-missing",
                    "warn",
                    "repository",
                    str(path),
                    "Create this plan file, or remove it from [project] plan in sk8r.toml.",
                )
    checks = (("pack-missing", config.project.pack),)
    if len(config.project.plans) == 1:
        checks = (("plan-missing", config.project.plan), *checks)
    for code, path in checks:
        try:
            present = resolve_inside(root, path).is_file()
        except (PathError, OSError):
            present = False
        if not present and not getattr(config.project, "plan_explicit" if code == "plan-missing" else "pack_explicit"):
            add(
                code.replace("missing", "not-adopted"),
                "ok",
                "repository",
                str(path),
                "Optional context pack document absent; run sk8r pack init to adopt it.",
            )
        elif not present:
            add(
                code, "warn", "repository", str(path), "Restore the configured document when adopting the context pack."
            )
    folder_findings(root, config, add)
    if config.project.kind == "general":
        general_findings(root, config, add)
        return Report(tuple(findings))
    if config_override is None and config.run:
        from sk8r import trust

        try:
            current = trust.status(config)
        except trust.TrustError as exc:
            add("trust-invalid", "warn", "trust", str(exc), "Fix or remove the trust file; nothing is approved.")
        else:
            if current.state == "needed":
                add(
                    "trust-needed",
                    "warn",
                    "trust",
                    f"{len(current.lines)} line{'' if len(current.lines) == 1 else 's'} of sk8r.toml decide{'s' if len(current.lines) == 1 else ''} "
                    "what sk8r runs; not approved on this machine.",
                    "Review and approve them; sk8r start, setup and verify ask before running.",
                    ("sk8r", "trust"),
                )
            elif current.state == "changed":
                add(
                    "trust-changed",
                    "warn",
                    "trust",
                    f"sk8r.toml's commands changed since you approved them "
                    f"({len(current.added)} added, {len(current.removed)} removed): "
                    + "; ".join(trust.changes(current, limit=3))
                    + ".",
                    "Review the changes and approve them; sk8r start, setup and verify ask before running.",
                    ("sk8r", "trust"),
                )
            else:
                add("trust-ready", "ok", "trust", "Commands approved on this machine.", "No action needed.")
    launcher = select_launcher("auto", sys.platform, which)
    fix = "No action needed."
    if launcher == "print":
        fix = (
            "Install missing wt/pwsh: winget install Microsoft.WindowsTerminal; winget install Microsoft.PowerShell"
            if sys.platform == "win32"
            else "brew install tmux"
            if sys.platform == "darwin"
            else "Install your distribution's tmux package."
        )
    add(
        "launcher-fallback" if launcher == "print" else "launcher-ready",
        "warn" if launcher == "print" else "ok",
        "terminal",
        f"auto selects {launcher} on {sys.platform}: "
        + ("no supported terminal tools found." if launcher == "print" else "required tools found on PATH."),
        fix,
    )
    from sk8r import trust
    from sk8r.t3 import build_scripts, owned_scripts, read_t3

    try:
        from sk8r.presets import preset_drift

        for drift in preset_drift(root, (root / "sk8r.toml").read_text(encoding="utf-8")):
            if drift.problem is not None:
                add(
                    "preset-invalid",
                    "warn",
                    "repository",
                    f"project preset {drift.preset} ({drift.path}) cannot be rendered: {drift.problem}",
                    f"Fix {drift.path}; sk8r presets show {drift.preset} shows the problems.",
                    ("sk8r", "presets", "show", drift.preset),
                )
            else:
                add(
                    "preset-drift",
                    "warn",
                    "repository",
                    f"sk8r.toml's profile {drift.profile} differs from project preset {drift.preset} "
                    f"({drift.path}): {', '.join(drift.keys)}.",
                    f"Update the profile from the preset (review the diff first), or change {drift.path}.",
                    ("sk8r", "init", "--preset", drift.preset, "--replace", drift.profile, "--dry-run"),
                )
    except (OSError, ValueError):
        pass  # sk8r.toml was already reported above when unreadable.

    profile_results = [
        f for name in ([profile] if profile else config.run) for f in profile_findings(config, name, variant)
    ]

    try:
        approved = trust.status(config).trusted
    except trust.TrustError:
        approved = False
    try:
        old, t3_data = read_t3(root / "t3.json")
        if not approved and any(
            str(s.get("command", "")).startswith("sk8r setup ") and s.get("runOnWorktreeCreate") is True
            for s in owned_scripts(t3_data)
        ):
            add(
                "t3-worktree-untrusted",
                "warn",
                "repository",
                "t3.json enables automatic setup without approval.",
                "Review with sk8r trust, or rewrite with sk8r run --t3 file.",
                ("sk8r", "trust"),
            )
        scope, _ = registration_scope(config, (*findings, *profile_results))
        if old is not None and scope is not None and owned_scripts(t3_data) != build_scripts(scope, trusted=approved):
            add(
                "t3-file-stale",
                "warn",
                "repository",
                "t3.json scripts differ from sk8r.toml.",
                "Refresh the shared scripts.",
                ("sk8r", "run", "--t3", "file"),
            )
    except (OSError, ValueError, SafeWriteError) as exc:
        add("t3-file-invalid", "warn", "repository", str(exc), "Correct t3.json before registration.")
    try:
        from sk8r import t3state
        from sk8r.t3settings import settings_path

        found = t3state.survey(settings_path())
        parts = []
        if found.leftovers:
            parts.append(f"sk8r buttons for {len(found.leftovers)} T3 project(s) sk8r no longer uses")
        if found.old_backups:
            parts.append(f"{len(found.old_backups)} old sk8r backup file(s) beside T3's settings")
        if parts:
            add(
                "t3-leftovers",
                "warn",
                "t3",
                "T3's settings folder holds " + " and ".join(parts) + ".",
                "Review them with sk8r t3 clean --dry-run; sk8r t3 clean removes them after asking.",
                ("sk8r", "t3", "clean"),
            )
    except (OSError, SafeWriteError):
        pass  # T3 absent or its settings unreachable: nothing of sk8r's to report there.
    except ValueError as exc:
        add(
            "t3-settings-invalid",
            "warn",
            "t3",
            f"sk8r cannot safely edit T3's settings: {exc}.",
            "Fix the file named in the message, or let T3 rewrite it, before sk8r adds or removes buttons.",
        )
    findings.extend(profile_results)
    return Report(tuple(findings))
