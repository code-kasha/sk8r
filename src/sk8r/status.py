"""Read-only status gathering and pure presentation of plan facts."""

import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from sk8r.config import CONFIG_PREVIEW_HINT, Config, ConfigError, ProjectSettings, load_config, parse_config
from sk8r.finish import status_facts as job_facts
from sk8r.finish import status_lines as finish_lines
from sk8r.git import GitError, PrivateLinkError, find_root, run_git, run_git_bytes
from sk8r.jobs import read_notes
from sk8r.paths import resolve_inside
from sk8r.plan import Task, next_tasks, parse_plan
from sk8r.questions import status_lines
from sk8r.records import (
    FIRST_COMMIT_FIX,
    NO_COMMITS,
    missing_records_config,
    missing_records_config_fix,
    resolve_records_branch,
)

# The status model is plain JSON-ready data: `sk8r status --json` prints it as it is.
StatusData = dict[str, Any]


def dirty_counts(raw: bytes) -> dict[str, int]:
    """Count the entries of ``git status --porcelain=v1 -z`` output.

    Conflicts are counted only as conflicts; one entry can be both staged and unstaged.
    """
    counts = {"staged": 0, "unstaged": 0, "untracked": 0, "conflicted": 0}
    entries = iter(raw.split(b"\0"))
    for entry in entries:
        if not entry:
            continue
        xy = entry[:2]
        if xy == b"??":
            counts["untracked"] += 1
        elif xy in (b"DD", b"AU", b"UD", b"UA", b"DU", b"AA", b"UU"):
            counts["conflicted"] += 1
        else:
            counts["staged"] += xy[0:1] != b" "
            counts["unstaged"] += xy[1:2] != b" "
        if b"R" in xy or b"C" in xy:
            next(entries, None)
    return counts


def plan_facts(text: str, config: Config) -> StatusData:
    """Project a plan's text onto the facts both renderers show.

    Pure: the same text and settings always give the same facts, whichever
    source (working tree, committed revision, later the index) the text came from.
    """
    plan = parse_plan(text, config)

    def task(t: Task) -> dict[str, Any]:
        return {"task": t.display_title, "assignee": t.assignee, "branch": t.field("branch"), "line": t.line}

    groups: dict[str | None, list[dict[str, Any]]] = {}
    names = {m.model or key: m.display_name for key, m in config.teammates.items()}
    for item in next_tasks(plan, config.pack):
        groups.setdefault(item.assignee, []).append(task(item))
    return {
        "progress": {"completed": plan.progress[0], "total": plan.progress[1]},
        "phases": [
            {"title": p.title, "line": p.line, "completed": p.progress[0], "total": p.progress[1]} for p in plan.phases
        ],
        "current_phase": plan.current_phase.title if plan.current_phase else None,
        "next_tasks": [
            {"assignee": a, "display_name": names.get(a, a) if a else "unassigned", "tasks": tasks}
            for a, tasks in groups.items()
        ],
        "locks": [task(t) for t in plan.tasks if not t.completed and t.field("branch")],
        "warnings": [asdict(w) for w in plan.warnings],
    }


@dataclass(frozen=True)
class Snapshot:
    """One reading of the repository: the status facts and the settings that produced them."""

    root: Path
    config: Config
    data: StatusData
    plan_text: str = ""


def gather_status(project: Path) -> StatusData:
    """Return the status model for the repository containing ``project``; see :func:`gather_snapshot`."""
    snapshot = gather_snapshot(project)
    data, root = snapshot.data, snapshot.root
    jobs = snapshot
    if data["source"]["kind"] == "working-tree":
        # Ordinary status previews working edits. The local-model lists describe committed jobs only.
        team = root / ".team"
        if not team.exists() and not team.is_symlink():
            try:
                if not read_notes(root):
                    return data
            except PrivateLinkError as exc:
                data["warnings"].append({"code": "notes-unread", "line": None, "message": str(exc)})
                return data
        if not run_git_bytes(["ls-tree", "--name-only", data["checkout"]["head"], "--", "sk8r.toml"], root):
            return data  # before the first committed registry there are no committed assignments
        try:
            jobs = gather_snapshot(root, committed_only=True)
        except (ConfigError, GitError, ValueError) as exc:
            # The status of the working files still prints, as in 1.3.0; only the local models' lists are left out.
            message = (
                f"{exc}; the tasks of local models are not listed until the committed settings and plan can be read"
            )
            data["warnings"].append({"code": "jobs-unread", "line": None, "message": message})
            return data
    facts, warnings = job_facts(jobs)
    data.update(facts)
    data["warnings"].extend(warnings)
    return data


def gather_snapshot(project: Path, *, committed_only: bool = False) -> Snapshot:
    """Gather the facts `sk8r status` prints; `sk8r pack` renders its block from the same reading.

    On the records branch the working tree's settings and plan are read; anywhere
    else the records branch's committed settings and plan are, without switching
    the checkout. With ``committed_only`` the committed ones are read on the records
    branch too, so only recorded claims count (`sk8r step`). Nothing is written.

    Raises:
        GitError: Git failed, there are no commits, or the records branch is missing.
        ConfigError: The local or the committed ``sk8r.toml`` is invalid.
        ValueError: A committed file or the plan is missing or is not valid UTF-8 or TOML.
    """
    root = find_root(project)
    try:
        head = run_git(["rev-parse", "--verify", "HEAD"], root).strip()
    except GitError as exc:
        try:
            state = run_git(
                ["--no-optional-locks", "status", "--porcelain=v2", "--branch", "--untracked-files=no"], root
            )
        except GitError:
            state = ""
        if "# branch.oid (initial)" in state.splitlines():
            raise GitError(f"{NO_COMMITS} {FIRST_COMMIT_FIX}") from exc
        raise GitError(f"Cannot read this repository's HEAD. Run `git status` to check the checkout.\n{exc}") from exc
    branch = run_git(["rev-parse", "--abbrev-ref", "HEAD"], root).strip()
    branch = None if branch == "HEAD" else branch
    dirty = dirty_counts(
        run_git_bytes(["--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all"], root)
    )
    local = load_config(root) if (root / "sk8r.toml").exists() or (root / "sk8r.toml").is_symlink() else None
    records = resolve_records_branch(root, local.project if local else ProjectSettings(name=""))
    try:
        revision = run_git(["rev-parse", "--verify", f"refs/heads/{records}^{{commit}}"], root).strip()
    except GitError as exc:
        raise GitError(f"records branch {records!r} missing or unreadable: {exc}") from exc
    warnings: list[dict[str, Any]] = []
    if local is None:
        warnings.append(
            {
                "code": "no-local-config",
                "line": None,
                "message": f"no local sk8r.toml; default records branch {records!r} was assumed",
            }
        )
    # The working tree's settings, when they are the source.
    config = local if branch == records and not committed_only else None
    working = config is not None
    label = f"working tree ({records})" if working else f"{records}@{revision[:7]} (committed)"

    def committed(path: PurePosixPath | str) -> str:
        kind = "sk8r.toml" if str(path) == "sk8r.toml" else f"plan {path}"
        entries = run_git_bytes(["ls-tree", "-r", "-z", "--name-only", revision], root).split(b"\0")
        if str(path).encode("utf-8") not in entries:
            if kind == "sk8r.toml":
                if local is not None:
                    raise ValueError(f"{missing_records_config(records)} {missing_records_config_fix(records)}")
                raise ValueError(f"{kind} is missing on {label}. {CONFIG_PREVIEW_HINT}")
            raise ValueError(f"{kind} is missing on {label}")
        try:
            return run_git_bytes(["show", f"{revision}:{path}"], root).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"{kind} on {label} is not valid UTF-8") from exc

    if config is None:
        try:
            config = parse_config(tomllib.loads(committed("sk8r.toml")), source=Path(f"{records}:sk8r.toml"))
        except tomllib.TOMLDecodeError as exc:
            raise ValueError(f"sk8r.toml on {label} is not valid TOML: {exc}") from exc
        keys: list[str] = []
        if local is not None:
            keys += [
                f"project.{k}"
                for k in ("records_branch", "plan", "pack", "pack_rules", "kind", "log")
                if getattr(local.project, k) != getattr(config.project, k)
            ]
            keys += [f"pack.{k}" for k in asdict(config.pack) if getattr(local.pack, k) != getattr(config.pack, k)]
            if local.teammates != config.teammates:
                keys.append("teammates")
            if local.agents != config.agents:
                keys.append("agents")
        if keys:
            warnings.append(
                {
                    "code": "config-disagreement",
                    "line": None,
                    "message": "local and recorded configuration disagree: " + ", ".join(keys),
                }
            )
    plan_path = config.project.plan
    available = (
        resolve_inside(root, plan_path).exists()
        if working
        else str(plan_path).encode("utf-8")
        in run_git_bytes(["ls-tree", "-r", "-z", "--name-only", revision], root).split(b"\0")
    )
    try:
        text = (
            ""
            if not available and not config.project.plan_explicit
            else (resolve_inside(root, plan_path).read_bytes().decode("utf-8") if working else committed(plan_path))
        )
    except FileNotFoundError as exc:
        raise ValueError(f"plan file missing on {label}: {plan_path}") from exc
    except UnicodeDecodeError as exc:
        raise ValueError(f"plan {plan_path} is not valid UTF-8") from exc
    facts = plan_facts(text, config)
    facts["warnings"] = warnings + facts["warnings"]
    data: StatusData = {
        "status_version": 1,
        "task_list": {
            "available": available,
            "suggestion": None if available else "Run sk8r pack init to adopt a task list.",
        },
        "checkout": {"branch": branch, "head": head, "detached": branch is None, "dirty": dirty},
        "source": {
            "label": label,
            "branch": records,
            "revision": None if working else revision,
            "kind": "working-tree" if working else "committed",
            "plan": str(plan_path),
        },
        **facts,
    }
    return Snapshot(root, config, data, text)


def render_status(data: StatusData) -> str:
    """Render the status model as the text `sk8r status` prints, without a final newline."""
    checkout = data["checkout"]
    identity = (
        f"{checkout['branch']} ({checkout['head'][:7]})"
        if checkout["branch"]
        else f"detached HEAD at {checkout['head'][:7]}"
    )
    lines = [
        f"Checkout: {identity}",
        "Dirty: " + ", ".join(f"{k}={v}" for k, v in checkout["dirty"].items()),
        "Source: " + data["source"]["label"],
        f"Progress: {data['progress']['completed']}/{data['progress']['total']}",
    ]
    if not data.get("task_list", {}).get("available", True):
        lines.append("No task list. Run sk8r pack init to adopt one.")
    lines += [f"  {p['title']}: {p['completed']}/{p['total']}" for p in data["phases"]]
    lines += ["Current phase: " + (data["current_phase"] or "none"), "Next tasks:"]
    for group in data["next_tasks"]:
        lines.append("  " + group["display_name"] + ":")
        lines += [f"    L{t['line']}: {t['task']}" for t in group["tasks"]]
    lines.append("Locks:")
    lines += [
        f"  L{t['line']}: {t['task']} | {t['assignee'] or 'unassigned'} | {t['branch']}" for t in data["locks"]
    ] or ["  none"]
    if "questions" in data:  # local models' questions (Step 11.5)
        lines += status_lines(data["questions"])
    lines += finish_lines(data)
    lines.append("Warnings:")
    lines += [
        f"  {w['code']}" + (f" L{w['line']}" if w["line"] else "") + ": " + w["message"] for w in data["warnings"]
    ] or ["  none"]
    if "protection" in data:  # general projects with declared folders (Phase 8): the backup gate
        lines.append("Protection: " + data["protection"]["line"])
    return "\n".join(lines)
