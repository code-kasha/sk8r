"""Direct, backed-up writes of the visible T3 project buttons.

sk8r writes only the buttons it owns, only for the one T3 project it is given, in the two lists
where T3 itself keeps project buttons. T3 project defaults are written only on request.
"""

import copy
import json
import os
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


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        duplicate = next(key for key in keys if keys.count(key) > 1)
        raise SettingsError(f"invalid T3 settings: the key {duplicate!r} appears twice in one object")
    return dict(pairs)


def load(raw: bytes | None) -> dict[str, Any]:
    """T3's settings from ``raw`` (None or empty: no file yet), after checking the whole layout sk8r edits.

    Run, undo and ``sk8r t3 clean`` all read through here, so none of them starts changing a file it would
    later find it cannot handle. Keys sk8r does not know are kept as they are.
    """
    if not raw:
        return {}
    try:
        data = json.loads(raw, object_pairs_hook=_unique)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SettingsError(f"invalid T3 settings: not valid JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise SettingsError("invalid T3 settings: expected a JSON object")
    direct = data.get("projectScriptOverrides", {})
    if not isinstance(direct, dict):
        raise SettingsError("invalid T3 settings: projectScriptOverrides must be an object")
    for project, items in direct.items():
        if not isinstance(items, list):
            raise SettingsError(f"invalid T3 settings: projectScriptOverrides.{project} must be a list")
    nested = data.get("projectSettingsOverrides", {})
    if not isinstance(nested, dict):
        raise SettingsError("invalid T3 settings: projectSettingsOverrides must be an object")
    for project, settings in nested.items():
        if not isinstance(settings, dict):
            raise SettingsError(f"invalid T3 settings: projectSettingsOverrides.{project} must be an object")
        if not isinstance(settings.get("defaultProjectScripts", []), list):
            raise SettingsError(
                f"invalid T3 settings: projectSettingsOverrides.{project}.defaultProjectScripts must be a list"
            )
    return data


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
    data = load(old)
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
    """Back up ``path``'s previous bytes in sk8r's own folder (never beside T3's file); keep the last 3."""
    from sk8r.t3state import backup as keep

    return keep(old)


def write(path: Path, old: bytes | None, new: bytes) -> str | None:
    """Back up then atomically replace with a final concurrent-change check."""
    saved = backup(path, old)
    replace_file(path, old, new)
    return saved
