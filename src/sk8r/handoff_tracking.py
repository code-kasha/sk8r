"""Track a saved project handoff in its workspace."""

import stat
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sk8r.handoff import HandoffError, parse_tracked_handoff, read_handoff_text, valid_handoff_id
from sk8r.safewrite import locked, read_regular, replace_file
from sk8r.tomlwriter import toml_key, toml_string
from sk8r.workspace_map import WORKSPACE_MAP, Entry, parse_map

_RECORD_FILE = "handoffs.toml"
_VERSION = 1
_REASON_LIMIT = 200


@dataclass(frozen=True)
class HandoffRecord:
    """The workspace's record of the issues originally handed to a project."""

    handoff_id: str
    given: date
    reason: str
    issues: tuple[int, ...]


def _valid_reason(reason: str) -> bool:
    return 0 < len(reason) <= _REASON_LIMIT and reason.isprintable() and bool(reason.strip())


def parse_records(raw: bytes | None) -> dict[str, HandoffRecord]:
    """Read a versioned workspace record, refusing invalid or unknown fields."""
    if raw is None:
        return {}
    data = tomllib.loads(raw.decode("utf-8"))
    version = data.get("schema_version")
    if type(version) is not int or version != _VERSION:
        raise HandoffError(f"{_RECORD_FILE}: expected schema_version = {_VERSION}")
    records = data.get("handoffs", {})
    if not isinstance(records, dict) or data.keys() - {"schema_version", "handoffs"}:
        raise HandoffError(f"{_RECORD_FILE}: invalid handoff table")
    result: dict[str, HandoffRecord] = {}
    for key, record in records.items():
        if not isinstance(record, dict) or record.keys() != {"handoff_id", "given", "reason", "issues"}:
            raise HandoffError(f"{_RECORD_FILE}: invalid record fields")
        handoff_id, given, reason, issues = (record[field] for field in ("handoff_id", "given", "reason", "issues"))
        if (
            not isinstance(handoff_id, str)
            or not valid_handoff_id(handoff_id)
            or type(given) is not date
            or not isinstance(reason, str)
            or not _valid_reason(reason)
            or not isinstance(issues, list)
            or not issues
            or any(type(issue) is not int or not 0 < issue <= 999_999_999 for issue in issues)
            or len(set(issues)) != len(issues)
        ):
            raise HandoffError(f"{_RECORD_FILE}: invalid handoff record")
        result[key] = HandoffRecord(handoff_id, given, reason, tuple(issues))
    return result


def _render_records(records: dict[str, HandoffRecord]) -> bytes:
    lines = [f"schema_version = {_VERSION}"]
    for key, record in records.items():
        issues = ", ".join(str(issue) for issue in record.issues)
        lines.extend(
            (
                "",
                f"[handoffs.{toml_key(key)}]",
                f"handoff_id = {toml_string(record.handoff_id)}",
                f"given = {record.given.isoformat()}",
                f"reason = {toml_string(record.reason)}",
                f"issues = [{issues}]",
            )
        )
    return ("\n".join(lines) + "\n").encode("utf-8")


def _workspace_folder(start: Path, *, explicit: bool) -> Path:
    if not start.is_dir():
        raise HandoffError("expected a workspace folder")
    for folder in (start,) if explicit else (start, *start.parents):
        try:
            (folder / WORKSPACE_MAP).lstat()
        except FileNotFoundError:
            if not explicit and ((folder / ".git").exists() or (folder / "sk8r.toml").exists()):
                raise HandoffError("inside a project; use --project to name the workspace folder")
        else:
            return folder
    raise HandoffError("no workspace map found; use --project to name the workspace folder")


def _map_directory(root: Path) -> Path:
    directory = (root / WORKSPACE_MAP).parent
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise HandoffError("expected a real .workspace directory")
    return directory


def _project_destinations(root: Path, entries: list[Entry]) -> dict[str, Path]:
    destinations: dict[str, Path] = {}
    seen: set[Path] = set()
    for entry in entries:
        path = entry.path.resolve()
        if path == root or not path.is_relative_to(root):
            raise HandoffError("workspace map contains a project path outside the workspace")
        if path in seen:
            raise HandoffError("workspace map contains duplicate project destinations")
        seen.add(path)
        destinations[entry.key] = path
    return destinations


def read_records(root: Path) -> dict[str, HandoffRecord]:
    """Read the workspace's saved handoffs without taking a write lock."""
    return parse_records(read_regular(_map_directory(root) / _RECORD_FILE))


def remaining_issues(project: Path, record: HandoffRecord) -> int:
    """Count unresolved original issues in the matching saved handoff."""
    try:
        raw = read_handoff_text(project, strict=True)
        handoff = parse_tracked_handoff(raw) if raw is not None else None
    except HandoffError as exc:
        raise HandoffError("could not read HANDOFF.md") from exc
    if handoff is None:
        raise HandoffError("HANDOFF.md is missing")
    if handoff.handoff_id != record.handoff_id:
        raise HandoffError("HANDOFF.md has a different handoff ID")
    if not handoff.issues.keys() >= set(record.issues):
        raise HandoffError("HANDOFF.md is missing an original issue")
    return sum(not handoff.issues[number] for number in record.issues)


def track(start: Path, key: str, reason: str, *, explicit: bool = False, replace: bool = False) -> bool:
    """Return whether the workspace record was written."""
    reason = reason.strip()
    if not _valid_reason(reason):
        raise HandoffError(f"--why must be one printable line of 1 to {_REASON_LIMIT} characters")
    start = start.resolve(strict=True)
    root = _workspace_folder(start, explicit=explicit)
    directory = _map_directory(root)
    map_file = root / WORKSPACE_MAP
    record_file = directory / _RECORD_FILE
    with locked(directory):
        _map_directory(root)
        map_bytes = read_regular(map_file)
        if map_bytes is None:
            raise HandoffError("workspace map disappeared")
        entries = parse_map(map_bytes.decode("utf-8"), root, strict=True)
        destinations = _project_destinations(root, entries)
        if not explicit and any(start.is_relative_to(path) for path in destinations.values()):
            raise HandoffError("inside a project; use --project to name the workspace folder")
        project = destinations.get(key)
        if project is None:
            raise HandoffError("unknown project key in the workspace map")
        raw = read_handoff_text(project, strict=True)
        if raw is None:
            raise HandoffError("project has no HANDOFF.md")
        handoff = parse_tracked_handoff(raw)
        old = read_regular(record_file)
        records = parse_records(old)
        if previous := records.get(key):
            if previous.handoff_id == handoff.handoff_id:
                return False
            if not replace:
                raise HandoffError("another handoff is tracked for this project; use --replace to record the new one")
        records[key] = HandoffRecord(handoff.handoff_id, date.today(), reason, tuple(handoff.issues))
        _map_directory(root)
        if (
            read_regular(map_file) != map_bytes
            or _project_destinations(root, entries) != destinations
            or read_handoff_text(project, strict=True) != raw
        ):
            raise HandoffError("the map or HANDOFF.md changed while tracking; run the command again")
        replace_file(record_file, old, _render_records(records))
        return True
