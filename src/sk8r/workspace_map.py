"""Read the workspace map shared by status and the guard hook."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

WORKSPACE_MAP = ".workspace/workspace.toml"


@dataclass(frozen=True)
class Entry:
    """A project in map order, with its optional status metadata."""

    path: Path
    name: str
    state: object
    note: object


def read_map(file: Path, *, strict: bool = False) -> list[Entry]:
    """Read entries relative to the workspace, preserving the order in the file."""
    if strict and not file.is_file():
        raise ValueError("expected a regular file")
    projects = tomllib.loads(file.read_text(encoding="utf-8")).get("projects", {})
    if strict and not isinstance(projects, dict):
        raise TypeError("projects must be a table")
    entries: list[Entry] = []
    for key, entry in projects.items():
        if strict and not isinstance(entry, dict):
            raise TypeError("each project must be a table")
        path, state, note = entry.get("path"), entry.get("state", "active"), entry.get("note", "")
        if strict and (not isinstance(path, str) or not path or "\0" in path):
            raise ValueError("each project must have a path")
        if strict and (not isinstance(state, str) or not isinstance(note, str)):
            raise ValueError("project state and note must be text")
        if path:
            entries.append(Entry(file.parent.parent / path, str(entry.get("name", key)), state, note))
    return entries
