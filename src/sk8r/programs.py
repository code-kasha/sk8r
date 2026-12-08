"""Portable program names and a PATH lookup that never consults the current folder."""

import os
import platform
import sys
from pathlib import Path

PYTHON_MISSING = "neither `python` nor `python3` found on PATH"


def program_name(folder: Path, program: str) -> str:
    """Expand the venv token or select the available name for bare Python on Linux."""
    if program == "{venv_python}":
        return str(folder / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python"))
    return python_program_name(program)


def python_program_name(program: str) -> str:
    """Use the available PATH spelling for bare Python on Linux."""
    if sys.platform == "linux" and program == "python" and not which(program) and which("python3"):
        return "python3"
    return program


def python_install_hint(program: str) -> str | None:
    """Explain how to restore a missing bare Python program on Linux."""
    if sys.platform != "linux" or program != "python":
        return None
    try:
        release = platform.freedesktop_os_release()
    except OSError:
        release = {}
    distro = {release.get("ID", ""), *release.get("ID_LIKE", "").split()}
    if distro & {"debian", "ubuntu"}:
        return "Install Python 3 with `sudo apt install python3`. For the `python` name, install `python-is-python3`."
    return "Install Python 3 with your system package manager and make `python3` available on PATH."


def _usable(candidate: str, windows: bool) -> bool:
    """A file (not a folder) that can be run; Windows has no execute bit to check."""
    if not os.path.exists(candidate) or os.path.isdir(candidate):
        return False
    return windows or os.access(candidate, os.X_OK)


def which(
    name: str,
    *,
    path: str | None = None,
    platform: str | None = None,
    pathext: str | None = None,
) -> str | None:
    """Find ``name`` on ``PATH`` the way a shell would, minus the current folder.

    ``shutil.which`` on Windows with Python 3.11 looks in the current directory before
    ``PATH``, so a repository that ships its own ``git.exe`` or ``python.exe`` could replace
    the program a plan names. This lookup only searches absolute ``PATH`` entries, in order;
    empty and relative entries (which mean the current folder) are skipped. Names containing
    a path separator are not looked up: callers resolve those against the repository.
    """
    if not name or "/" in name or "\\" in name:
        return None
    # The running operating system decides by default (os.name), so tests that simulate another
    # platform for plans never make Git or launcher lookups search for Windows programs on Linux.
    windows = platform == "win32" if platform is not None else os.name == "nt"
    entries = (os.environ.get("PATH", "") if path is None else path).split(os.pathsep)
    if windows:
        extensions = [
            ext.lower() for ext in (pathext or os.environ.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD").split(";") if ext
        ]
        names = [name] if Path(name).suffix.lower() in extensions else [name + ext for ext in extensions]
    else:
        names = [name]
    seen: set[str] = set()
    for entry in entries:
        entry = entry.strip().strip('"')
        if not entry or not os.path.isabs(entry):
            continue
        key = os.path.normcase(entry)
        if key in seen:
            continue
        seen.add(key)
        for candidate_name in names:
            candidate = os.path.join(entry, candidate_name)
            if _usable(candidate, windows):
                return candidate
    return None


def tool(name: str) -> str:
    """The absolute path of a helper tool such as Git, or its bare name when it is not found.

    Returning the bare name keeps the caller's "not installed" error path unchanged.
    """
    return which(name) or name
