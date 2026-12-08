"""Read local pip requirements to flag a known Windows setup problem."""

import re
from pathlib import Path, PureWindowsPath

from sk8r.config import Commands

_COMMENT = re.compile(r"(^|\s)#.*$")
_INCLUDE = re.compile(r"^(?:-r\s*|--requirement(?:\s+|=))(.+)$")
_UWSGI = re.compile(r"^uwsgi(?=$|[\s\[<>=!~@])", re.IGNORECASE)
_MAX_BYTES = 256 * 1024
_MAX_FILES = 64


def _local_file(root: Path, folder: Path, name: str) -> Path | None:
    """Resolve only regular files inside the repository, with no URL or variable expansion."""
    if not name or ":" in name or "${" in name or PureWindowsPath(name).anchor:
        return None
    try:
        path = (folder / name).resolve()
        return path if path.is_relative_to(root) and path.is_file() else None
    except (OSError, RuntimeError, ValueError):
        return None


def _uwsgi_source(root: Path, first: Path) -> Path | None:
    """Find an unconditional uWSGI requirement, following local ``-r`` includes."""
    pending = [first]
    seen: set[Path] = set()
    while pending and len(seen) < _MAX_FILES:
        path = pending.pop()
        if path in seen:
            continue
        seen.add(path)
        try:
            with path.open("rb") as stream:
                raw = stream.read(_MAX_BYTES + 1)
            if len(raw) > _MAX_BYTES:
                continue
            lines = raw.decode("utf-8-sig").splitlines()
        except (OSError, UnicodeError):
            continue
        for raw_line in lines:
            line = _COMMENT.sub("", raw_line).strip()
            if ";" not in line and _UWSGI.match(line):
                return path.relative_to(root)
            if include := _INCLUDE.match(line):
                name = include[1].strip()
                if len(name) > 1 and name[0] in "\"'" and name[0] == name[-1]:
                    name = name[1:-1]
                nested = _local_file(root, path.parent, name)
                if nested is not None and nested not in seen:
                    pending.append(nested)
    return None


def uwsgi_requirements(root: Path, folder: Path, commands: Commands) -> list[tuple[str, Path]]:
    """Return pip's selected filenames paired with the files declaring uWSGI."""
    root = root.resolve()
    result: list[tuple[str, Path]] = []
    for command in commands:
        if command[1:4] != ("-m", "pip", "install"):
            continue
        args = iter(command[4:])
        for arg in args:
            if arg in ("-r", "--requirement"):
                name = next(args, "")
            elif include := _INCLUDE.fullmatch(arg):
                name = include[1]
            else:
                continue
            selected = _local_file(root, folder, name)
            if selected is not None and (source := _uwsgi_source(root, selected)) is not None:
                item = (name, source)
                if item not in result:
                    result.append(item)
    return result
