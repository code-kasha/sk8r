"""
Written by: Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/programs.md
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

_MAX_LINKS = 40
_DEFAULT_SUFFIXES = ".COM;.EXE;.BAT;.CMD"


def _tidy(path: Path) -> Path:
    if os.name == "nt" and not str(path).startswith("\\\\?\\"):
        return Path(os.path.normpath(path))
    return path


def _route(path: Path) -> Iterator[tuple[Path, bool]]:
    path = _tidy(path)
    pending, seen = [path], {path}
    while pending:
        current = pending.pop()
        for step in (current, *current.parents):
            try:
                target = os.readlink(step)
            except (OSError, ValueError):
                yield step, False
                continue
            yield step, True
            following = _tidy(step.parent / target / current.relative_to(step))
            if following not in seen:
                if len(seen) > _MAX_LINKS:
                    raise RuntimeError(f"too many links: {path}")
                seen.add(following)
                pending.append(following)


def _is_supplied_by(program: Path, starts: tuple[Path, ...], roots: tuple[Path, ...]) -> bool:
    try:
        final = program.resolve(strict=True)
    except (OSError, RuntimeError):
        final = program
    try:
        route = dict(_route(program))
        placed = dict.fromkeys((program, final, *(step for step, is_link in route.items() if is_link)))
        if any(os.path.samefile(place.parent, start) for place in placed for start in starts):
            return True
        steps = dict.fromkeys((final, *final.parents, *route))
        return any(os.path.samefile(step, root) for step in steps for root in roots)
    except (OSError, RuntimeError, ValueError):
        return True


def project_folder(start: Path) -> Path | None:
    try:
        start = Path(start).resolve()
    except (OSError, RuntimeError):
        start = Path(start).absolute()
    try:
        home = Path.home().resolve()
    except (OSError, RuntimeError):
        home = None
    folders = [folder for folder in (start, *start.parents) if home is None or not home.is_relative_to(folder)]
    for marker in (".git", "sk8r.toml"):
        for folder in reversed(folders):
            if os.path.lexists(folder / marker):
                return folder
    return start if start in folders and start != start.parent else None


def _project_places(project: Path) -> tuple[tuple[Path, ...], tuple[Path, ...]]:
    starts = [Path(project)]
    try:
        starts.append(Path.cwd())
    except OSError:
        pass
    roots = dict.fromkeys(project_folder(start) for start in starts)
    return (
        tuple(start for start in starts if start.is_dir()),
        tuple(root for root in roots if root is not None and root.is_dir()),
    )


def _file_names(name: str, suffixes: tuple[str, ...] | None) -> tuple[str, ...]:
    if os.name != "nt":
        return (name,)
    if suffixes is None:
        raw = os.environ.get("PATHEXT") or _DEFAULT_SUFFIXES
        suffixes = tuple(suffix.lower() for suffix in raw.split(";") if suffix)
    return (name,) if Path(name).suffix.lower() in suffixes else tuple(name + suffix for suffix in suffixes)


def _is_runnable(candidate: Path) -> bool:
    if not os.path.exists(candidate) or os.path.isdir(candidate):
        return False
    return os.name == "nt" or os.access(candidate, os.X_OK)


def find_program(name: str, *, project: Path, suffixes: tuple[str, ...] | None = None) -> str | None:
    if not name or "/" in name or "\\" in name:
        return None
    names = _file_names(name, suffixes)
    raw_path = os.environ.get("PATH", "" if os.name == "nt" else os.defpath)
    entries = dict.fromkeys(entry.strip().strip('"') for entry in raw_path.split(os.pathsep))
    places: tuple[tuple[Path, ...], tuple[Path, ...]] | None = None
    for entry in entries:
        if not entry or not Path(entry).is_absolute():
            continue
        for file_name in names:
            candidate = Path(entry, file_name)
            if not _is_runnable(candidate):
                continue
            if places is None:
                places = _project_places(project)
            if not _is_supplied_by(candidate, *places):
                return str(candidate)
    return None
