"""Direct, backed-up writes of the visible T3 project buttons."""

import copy
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from sk8r.safewrite import read_regular, replace_file


class SettingsError(ValueError):
    """Invalid persisted data; refuse to write."""


def settings_path(path: Path | None = None) -> Path:
    """Resolve an explicit path, environment override, or the T3 default."""
    from sk8r.defaults import load

    return (
        (path or Path(os.environ.get("SK8R_T3_SETTINGS") or load().get("t3.settings", "~/.t3/userdata/settings.json")))
        .expanduser()
        .absolute()
    )


def owned(script: Any) -> bool:
    """Recognize generated ids and ids renamed by T3's importer."""
    return isinstance(script, dict) and (
        str(script.get("id", "")).startswith("sk8r-")
        or str(script.get("command", "")).startswith(("sk8r start ", "sk8r setup ", "sk8r verify "))
    )


def merge(items: list[Any], scripts: list[dict[str, Any]]) -> list[Any]:
    """Insert replacements at the first owned position, keeping foreign order."""
    result = []
    inserted = False
    for item in items:
        if owned(item):
            if not inserted:
                result.extend(scripts)
                inserted = True
        else:
            result.append(item)
    if not inserted:
        result.extend(scripts)
    return result


def plan(
    path: Path,
    project: str,
    scripts: list[dict[str, Any]],
    project_defaults: dict[str, Any] | None = None,
    override: bool = False,
) -> tuple[bytes | None, bytes]:
    """Validate settings and return original and updated bytes without writing."""
    old = read_regular(path)
    data = json.loads(old) if old is not None else {}
    if not isinstance(data, dict):
        raise SettingsError("invalid T3 settings: expected a JSON object")
    new = copy.deepcopy(data)
    for key in ("projectScriptOverrides", "projectSettingsOverrides"):
        mapping = new.setdefault(key, {})
        if not isinstance(mapping, dict):
            raise SettingsError(f"invalid T3 settings: {key} must be an object")
    direct = new["projectScriptOverrides"]
    settings = new["projectSettingsOverrides"].setdefault(project, {})
    if not isinstance(settings, dict):
        raise SettingsError("invalid T3 project settings: expected an object")
    for mapping, key in ((direct, project), (settings, "defaultProjectScripts")):
        items = mapping.get(key, [])
        if not isinstance(items, list):
            raise SettingsError("invalid T3 scripts: expected a list")
        mapping[key] = merge(items, scripts)
    for key, value in (project_defaults or {}).items():
        if key not in settings or override:
            settings[key] = value
    if data == new and old is not None:
        return old, old
    suffix = "\n" if old is None or old.endswith(b"\n") else ""
    return old, (json.dumps(new, indent=2, ensure_ascii=False) + suffix).encode("utf-8")


def backup(path: Path, old: bytes | None) -> str | None:
    """Create an exclusive timestamped backup, never replacing a previous one."""
    if old is None:
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = path.with_name(path.name + ".bak-sk8r-" + stamp)
    candidate = base
    index = 0
    while True:
        try:
            with candidate.open("xb") as handle:
                handle.write(old)
            return str(candidate)
        except FileExistsError:
            index += 1
            candidate = base.with_name(base.name + f"-{index}")


def write(path: Path, old: bytes | None, new: bytes) -> str | None:
    """Back up then atomically replace with a final concurrent-change check."""
    saved = backup(path, old)
    replace_file(path, old, new)
    return saved
