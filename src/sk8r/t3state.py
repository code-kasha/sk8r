"""What sk8r keeps about T3 on this machine: remembered project ids, settings backups, leftovers.

Everything here lives in sk8r's own folder (beside ``defaults.toml``), never in T3's folder and
never in a repository. sk8r reads no T3 database: a project id is known only when the model in
T3 passed it (``--t3-project``) or an earlier run on this machine remembered it.
"""

import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sk8r.safewrite import read_regular, replace_file

BACKUPS_KEPT = 3
_BACKUP = re.compile(r"settings-\d{8}-\d{6}(-\d+)?\.json")
OLD_BACKUP_GLOB = "*.bak-sk8r-*"


class T3StateError(ValueError):
    """sk8r's own T3 records are unreadable; nothing is written."""


def folder() -> Path:
    """sk8r's own folder on this machine, beside ``defaults.toml``."""
    from sk8r import defaults

    return defaults.defaults_path().parent


def projects_path() -> Path:
    """The remembered T3 project ids, one per repository."""
    return folder() / "t3-projects.json"


def backups_folder() -> Path:
    """Where T3 settings backups go before sk8r writes them."""
    return folder() / "t3-backups"


def repository_key(root: Path) -> tuple[str, Path]:
    """The main checkout of ``root``, so linked worktrees share one T3 project."""
    from sk8r.git import run_git

    try:
        common = Path(run_git(["rev-parse", "--git-common-dir"], root).strip())
        common = (root / common).resolve() if not common.is_absolute() else common.resolve()
        main = common.parent if common.name == ".git" else root.resolve()
    except (OSError, ValueError):
        main = root.resolve()
    return os.path.normcase(str(main)), main


def _read() -> tuple[bytes | None, dict[str, Any]]:
    raw = read_regular(projects_path())
    try:
        data = json.loads(raw) if raw is not None else {"version": 1, "repositories": {}}
    except ValueError as exc:
        raise T3StateError(f"{projects_path()} is not valid JSON; fix or remove it") from exc
    if not isinstance(data, dict) or not isinstance(data.get("repositories"), dict):
        raise T3StateError(f"{projects_path()} is not a sk8r T3 project list; fix or remove it")
    return raw, data


def remembered(root: Path) -> str | None:
    """The T3 project id an earlier run recorded for this repository, if any."""
    key, _ = repository_key(root)
    entry = _read()[1]["repositories"].get(key)
    project = entry.get("project") if isinstance(entry, dict) else None
    return project if isinstance(project, str) and project else None


def remember(root: Path, project: str) -> None:
    """Record ``project`` for this repository; a replaced id is kept as ``earlier`` for clean-up."""
    key, main = repository_key(root)
    raw, data = _read()
    entry = data["repositories"].get(key)
    entry = entry if isinstance(entry, dict) else {}
    earlier = [p for p in entry.get("earlier", []) if isinstance(p, str) and p != project]
    if entry.get("project") not in (None, project):
        earlier.append(entry["project"])
    if entry.get("project") == project and entry.get("root") == str(main):
        return
    data["repositories"][key] = {
        "root": str(main),
        "project": project,
        "earlier": earlier,
        "updated": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    projects_path().parent.mkdir(parents=True, exist_ok=True)
    replace_file(projects_path(), raw, (json.dumps(data, indent=2) + "\n").encode("utf-8"))


def forget(keys: list[str], cleaned: set[str]) -> None:
    """Drop repositories that are gone and earlier ids whose buttons were removed."""
    raw, data = _read()
    repositories = data["repositories"]
    changed = False
    for key in keys:
        changed |= repositories.pop(key, None) is not None
    for entry in repositories.values():
        if isinstance(entry, dict) and isinstance(entry.get("earlier"), list):
            kept = [p for p in entry["earlier"] if p not in cleaned]
            changed |= kept != entry["earlier"]
            entry["earlier"] = kept
    if changed and raw is not None:
        replace_file(projects_path(), raw, (json.dumps(data, indent=2) + "\n").encode("utf-8"))


def backup(old: bytes | None) -> str | None:
    """Save T3's settings before a write, in sk8r's folder, keeping the newest ``BACKUPS_KEPT``."""
    if old is None:
        return None
    target = backups_folder()
    target.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = target / f"settings-{stamp}.json"
    index = 0
    while True:
        try:
            with candidate.open("xb") as handle:
                handle.write(old)
            break
        except FileExistsError:
            index += 1
            candidate = target / f"settings-{stamp}-{index}.json"
    saved = sorted(
        (p for p in target.iterdir() if _BACKUP.fullmatch(p.name) and p.is_file()),
        key=lambda p: (p.stat().st_mtime_ns, p.name),
    )
    for stale in saved[:-BACKUPS_KEPT]:
        if stale != candidate:
            stale.unlink(missing_ok=True)
    return str(candidate)


@dataclass(frozen=True)
class Leftover:
    """sk8r buttons in T3's settings for a project sk8r no longer uses."""

    project: str
    buttons: int
    reason: str
    repository: str | None = None


@dataclass(frozen=True)
class Survey:
    """sk8r's footprint in T3's settings, as far as sk8r can tell without T3's database."""

    leftovers: tuple[Leftover, ...]
    unrecorded: tuple[Leftover, ...]
    in_use: tuple[str, ...]
    old_backups: tuple[Path, ...]
    gone_keys: tuple[str, ...]


def owned_count(settings: dict[str, Any], project: str) -> int:
    """How many sk8r buttons ``project`` holds in T3's settings."""
    from sk8r.t3settings import owned

    direct = settings.get("projectScriptOverrides", {})
    items = direct.get(project, []) if isinstance(direct, dict) else []
    return sum(1 for item in items if owned(item)) if isinstance(items, list) else 0


def _projects_with_buttons(settings: dict[str, Any]) -> dict[str, int]:
    from sk8r.t3settings import owned

    found: dict[str, int] = {}
    direct = settings.get("projectScriptOverrides", {})
    nested = settings.get("projectSettingsOverrides", {})
    for project in {*(direct if isinstance(direct, dict) else {}), *(nested if isinstance(nested, dict) else {})}:
        lists = [direct.get(project) if isinstance(direct, dict) else None]
        inner = nested.get(project) if isinstance(nested, dict) else None
        lists.append(inner.get("defaultProjectScripts") if isinstance(inner, dict) else None)
        count = max((sum(1 for i in items if owned(i)) for items in lists if isinstance(items, list)), default=0)
        if count:
            found[project] = count
    return found


def survey(settings_file: Path) -> Survey:
    """Classify every project in T3's settings that carries sk8r buttons."""
    raw = read_regular(settings_file)
    settings = json.loads(raw) if raw is not None else {}
    if not isinstance(settings, dict):
        raise T3StateError("invalid T3 settings: expected a JSON object")
    repositories = _read()[1]["repositories"]
    current: dict[str, tuple[str, str]] = {}
    earlier: dict[str, str] = {}
    gone: list[str] = []
    for key, entry in repositories.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("project"), str):
            continue
        root = str(entry.get("root", ""))
        alive = bool(root) and (Path(root) / "sk8r.toml").is_file()
        if not alive:
            gone.append(key)
        current[entry["project"]] = (root, "in use" if alive else "its repository or sk8r.toml is gone")
        for project in entry.get("earlier", []):
            if isinstance(project, str):
                earlier.setdefault(project, entry["project"])
    leftovers: list[Leftover] = []
    unrecorded: list[Leftover] = []
    in_use: list[str] = []
    for project, count in sorted(_projects_with_buttons(settings).items()):
        if project in current:
            root, reason = current[project]
            if reason == "in use":
                in_use.append(project)
            else:
                leftovers.append(Leftover(project, count, reason, root))
        elif project in earlier:
            leftovers.append(Leftover(project, count, f"replaced by T3 project {earlier[project]}"))
        else:
            unrecorded.append(Leftover(project, count, "not recorded by sk8r on this machine"))
    old = tuple(sorted(p for p in settings_file.parent.glob(OLD_BACKUP_GLOB) if p.is_file()))
    return Survey(tuple(leftovers), tuple(unrecorded), tuple(in_use), old, tuple(gone))


def without_buttons(settings: dict[str, Any], projects: set[str]) -> dict[str, Any]:
    """A copy of ``settings`` with sk8r's buttons removed from ``projects``, and nothing else changed.

    A list or project entry left empty by the removal is dropped, so nothing sk8r added stays behind.
    """
    import copy

    from sk8r.t3settings import owned

    new = copy.deepcopy(settings)
    direct = new.get("projectScriptOverrides")
    nested = new.get("projectSettingsOverrides")
    for project in projects:
        if isinstance(direct, dict) and isinstance(direct.get(project), list):
            direct[project] = [item for item in direct[project] if not owned(item)]
            if not direct[project]:
                del direct[project]
        inner = nested.get(project) if isinstance(nested, dict) else None
        if isinstance(inner, dict) and isinstance(inner.get("defaultProjectScripts"), list):
            inner["defaultProjectScripts"] = [item for item in inner["defaultProjectScripts"] if not owned(item)]
            if not inner["defaultProjectScripts"]:
                del inner["defaultProjectScripts"]
            if not inner and isinstance(nested, dict):
                del nested[project]
    return new


def clean(
    settings_file: Path, projects: list[str], *, dry_run: bool = False, yes: bool = False, as_json: bool = False
) -> int:
    """Show sk8r's leftovers in T3's settings, then remove them after one confirmation.

    Removed: sk8r buttons of projects whose repository is gone or whose id was replaced, sk8r
    buttons of projects named with ``--project``, and old sk8r backups beside T3's settings.
    Never touched: buttons sk8r does not own, any other setting, and projects still in use.
    """
    import sys

    found = survey(settings_file)
    raw = read_regular(settings_file)
    settings = json.loads(raw) if raw is not None else {}
    if not isinstance(settings, dict):
        raise T3StateError("invalid T3 settings: expected a JSON object")
    named = {project: owned_count(settings, project) for project in projects}
    leftover_ids = {leftover.project for leftover in found.leftovers}
    targets = leftover_ids | {project for project, count in named.items() if count}
    plan: list[dict[str, Any]] = []
    lines = [f"T3 settings: {settings_file}"]
    for leftover in found.leftovers:
        lines.append(
            f"  Remove {leftover.buttons} sk8r button(s) from T3 project {leftover.project}: {leftover.reason}."
        )
        plan.append({"action": "remove buttons", "project": leftover.project, "reason": leftover.reason})
    for project, count in named.items():
        if project in leftover_ids:
            continue
        if count:
            lines.append(f"  Remove {count} sk8r button(s) from T3 project {project}: asked for with --project.")
            plan.append({"action": "remove buttons", "project": project, "reason": "asked for"})
        else:
            lines.append(f"  T3 project {project} has no sk8r buttons; nothing to remove there.")
    for path in found.old_backups:
        lines.append(f"  Delete {path.name}: an old sk8r backup beside T3's settings.")
        plan.append({"action": "delete old backup", "path": str(path)})
    for leftover in found.unrecorded:
        if leftover.project not in targets:
            lines.append(
                f"  Kept: T3 project {leftover.project} has {leftover.buttons} sk8r button(s) that sk8r has no record "
                f"of on this machine. If that project is gone from T3, remove them with --project {leftover.project}."
            )
    if found.in_use:
        lines.append(f"  In use, kept: {len(found.in_use)} project(s) whose repositories still have sk8r.toml.")
    if as_json:
        print(json.dumps({"settings": str(settings_file), "plan": plan, "in_use": list(found.in_use)}))
    else:
        print("\n".join(lines))
    if not plan:
        if not as_json:
            print("Nothing to clean.")
        return 0
    if dry_run:
        return 0
    if not yes:
        try:
            confirmed = sys.stdin.isatty() and input("Remove these? [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            confirmed = False
        if not confirmed:
            print("sk8r: confirmation required; review the list and use --yes.", file=sys.stderr)
            return 1
    if targets:
        new = without_buttons(settings, targets)
        if new != settings:
            saved = backup(raw)
            suffix = "\n" if raw is None or raw.endswith(b"\n") else ""
            replace_file(settings_file, raw, (json.dumps(new, indent=2, ensure_ascii=False) + suffix).encode("utf-8"))
            if not as_json:
                print(f"Removed sk8r buttons from {len(targets)} T3 project(s); backup: {saved}. In T3, press Ctrl+R.")
    for path in found.old_backups:
        path.unlink(missing_ok=True)
    if found.old_backups and not as_json:
        print(f"Deleted {len(found.old_backups)} old backup file(s).")
    forget(list(found.gone_keys), targets)
    return 0
