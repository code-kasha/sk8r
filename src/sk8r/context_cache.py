"""Private compaction estimates shared by the installer and the prompt hook."""

import hashlib
import json
import os
import stat
import sys
from pathlib import Path

from sk8r import context

CACHE_ENTRIES = 256
CACHE_BYTES = 32 * 1024


def home(env_name: str, default: Path) -> Path:
    """Use an absolute tool or state directory override."""
    value = os.environ.get(env_name, "")
    path = Path(value)
    return path if "\0" not in value and path.is_absolute() else default


def state_directory() -> Path:
    """Return sk8r's per-user local state directory."""
    default = Path.home()
    if sys.platform == "win32":
        return home("LOCALAPPDATA", default / "AppData" / "Local") / "sk8r"
    return home("XDG_STATE_HOME", default / ".local" / "state") / "sk8r"


def cache_file(tool: str) -> Path:
    """Locate a tool's cache without consulting Git or walking the transcript store."""
    return state_directory() / "context-cache" / f"{tool}.json"


def profile_key(tool: str, usage: context.Usage, transcript: Path) -> str | None:
    """Match model, runtime and effective window across tool versions."""
    if not usage.runtime or None in usage.runtime or (tool == "codex" and usage.window is None):
        return None
    # Claude's transcript does not label the window. Keep its project buckets
    # separate so one project's settings cannot teach another project's hook.
    project = context.normalized_path(str(transcript.parent)) if tool == "claude" else None
    identity = (tool, usage.model, usage.runtime, usage.window, project)
    return hashlib.sha256(json.dumps(identity).encode("ascii")).hexdigest()


def learned_point(tool: str, usage: context.Usage, transcript: Path, now: float) -> int | None:
    """Read the bounded cache, falling back when it is missing, invalid or stale."""
    key = profile_key(tool, usage, transcript)
    if key is None:
        return None
    try:
        path = cache_file(tool)
        if not stat.S_ISREG(path.lstat().st_mode):
            return None
        with path.open("rb") as stream:
            raw = stream.read(CACHE_BYTES + 1)
        if len(raw) <= CACHE_BYTES:
            row = context.table(context.table(json.loads(raw)).get(key))
            expiry = context.positive_int(row.get("expires"))
            if expiry is not None and expiry > now:
                return context.positive_int(row.get("point"))
    except (OSError, ValueError, RecursionError):
        pass
    return None
