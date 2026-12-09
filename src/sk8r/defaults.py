"""User-level defaults, strict validation and conservative TOML editing."""

import json
import math
import os
import re
import sys
import tomllib
from contextvars import ContextVar
from pathlib import Path
from typing import Any, NoReturn

from sk8r.safewrite import read_regular, replace_file


class DefaultsError(ValueError):
    """An invalid user file must stop every consumer with a clear diagnostic."""


OVERRIDE: ContextVar[Path | None] = ContextVar("defaults_path", default=None)
BUILTINS: dict[str, Any] = {
    "pack.adopt": False,
    "run.launcher": "auto",
    "run.check_timeout": 60,
    "t3.register": "auto",
    "t3.settings": "~/.t3/userdata/settings.json",
    "t3.project.model": None,
    "t3.project.thread_env_mode": None,
}


def defaults_path(path: Path | None = None) -> Path:
    """Resolve without reading the platform's user configuration directory."""
    explicit = path or OVERRIDE.get() or os.environ.get("SK8R_DEFAULTS")
    if explicit:
        return Path(explicit).expanduser().absolute()
    if sys.platform == "win32":
        base = Path(os.environ["APPDATA"])
    else:
        base = Path(os.environ["XDG_CONFIG_HOME"]) if os.environ.get("XDG_CONFIG_HOME") else Path.home() / ".config"
    return base / "sk8r" / "defaults.toml"


def validate(data: dict[str, Any]) -> dict[str, Any]:
    """Reject unknown locations and invalid values before any write."""
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError("defaults schema_version: must be 1")
    result: dict[str, Any] = {}
    tables = {
        "": {"schema_version", "choices", "run", "t3", "env", "pack", "folders", "checkpoints"},
        "checkpoints": {"dir"},
        "pack": {"adopt"},
        "run": {"launcher", "check_timeout"},
        "t3": {"register", "settings", "project"},
        "t3.project": {"model", "thread_env_mode"},
        "env": {"defaults"},
    }

    def walk(table: dict[str, Any], location: str) -> None:
        for key, value in table.items():
            dotted = f"{location}.{key}" if location else key
            if location in tables and key not in tables[location]:
                raise ValueError(f"defaults {dotted}: unknown key")
            if dotted == "folders":
                result["folders"] = _folder_overrides(value)
                continue
            if dotted in {*tables, "choices", "env.defaults"}:
                if not isinstance(value, dict):
                    raise ValueError(f"defaults {dotted}: must be a table")
                walk(value, dotted)
            elif dotted != "schema_version":
                result[dotted] = value

    walk(data, "")
    for key, value in result.items():
        valid = True
        if key == "pack.adopt":
            valid = type(value) is bool
        elif key.startswith("choices."):
            from importlib import resources

            names = set()
            for resource in resources.files("sk8r").joinpath("presets").iterdir():
                if resource.name.endswith(".toml"):
                    names.update(tomllib.loads(resource.read_text(encoding="utf-8")).get("params", {}))
            if key.removeprefix("choices.") not in names:
                raise ValueError(f"defaults {key}: unknown key")
            valid = isinstance(value, str)
        elif key.startswith("env.defaults."):
            from sk8r.appenv import validate as validate_env

            valid = not validate_env({"defaults": {key.removeprefix("env.defaults."): value}})
        elif key == "run.launcher":
            valid = value in ("auto", "wt", "tmux", "terminal", "print")
        elif key == "run.check_timeout":
            valid = type(value) in (int, float) and math.isfinite(value) and value > 0
        elif key == "t3.register":
            valid = value in ("auto", "file", "settings", "tool", "both", "off")
        elif key == "t3.settings":
            valid = isinstance(value, str) and bool(value)
        elif key == "checkpoints.dir":
            valid = isinstance(value, str) and bool(re.match(r"^(?:[A-Za-z]:[/\\]|/|~/)", value))
        elif key == "folders":
            continue
        elif key == "t3.project.thread_env_mode":
            valid = value in ("local", "worktree")
        elif key == "t3.project.model":
            if isinstance(value, dict) and set(value) - {"instance", "model"}:
                unknown = next(iter(set(value) - {"instance", "model"}))
                raise ValueError(f"defaults {key}.{unknown}: unknown key")
            valid = (
                isinstance(value, dict)
                and set(value) == {"instance", "model"}
                and all(isinstance(v, str) and v for v in value.values())
            )
        if not valid:
            raise ValueError(f"defaults {key}: invalid value")
    return result


def _invalid(message: str) -> NoReturn:
    raise ValueError(message)


def _folder_overrides(value: Any) -> dict[str, dict[str, str]]:
    """``[folders."<project>".<name>] path = "..."``: this machine's location of a project's folder."""
    # ValueError, not TypeError: load() reports every invalid defaults file the same way.
    if not isinstance(value, dict):
        _invalid("defaults folders: must be a table")
    result: dict[str, dict[str, str]] = {}
    for project, names in value.items():
        if not isinstance(names, dict):
            _invalid(f"defaults folders.{project}: must be a table of folder names")
        result[project] = {}
        for name, entry in names.items():
            where = f"defaults folders.{project}.{name}"
            if not isinstance(entry, dict) or set(entry) != {"path"}:
                raise ValueError(f"{where}: must be a table with only path")
            path = entry["path"]
            if not isinstance(path, str) or not re.match(r"^(?:[A-Za-z]:[/\\]|/|~/)", path):
                raise ValueError(f"{where}.path: must be absolute (a drive or '/' path, or '~/')")
            result[project][name] = path
    return result


def load(path: Path | None = None) -> dict[str, Any]:
    """A missing file supplies no overrides; malformed files always fail."""
    target = defaults_path(path)
    raw = read_regular(target)
    if raw is None:
        return {}
    try:
        return validate(tomllib.loads(raw.decode("utf-8")))
    except ValueError as exc:
        raise DefaultsError(f"{target}: {exc}") from exc


def literal(value: Any) -> str:
    """Encode the small supported TOML value vocabulary."""
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{k} = {literal(v)}" for k, v in value.items()) + " }"
    return json.dumps(value, ensure_ascii=False)


def edit(path: Path, key: str, value: str | None) -> None:
    """Validate and atomically edit a single assignment, preserving surrounding bytes."""
    old = read_regular(path)
    text = old.decode("utf-8") if old is not None else "schema_version = 1\n"
    existing = validate(tomllib.loads(text))
    section, _, name = key.rpartition(".")
    if not section or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", name):
        raise ValueError(f"defaults {key}: invalid key")
    try:
        parsed = tomllib.loads("value = " + str(value))["value"] if value is not None else None
    except tomllib.TOMLDecodeError:
        parsed = value
    if key in ("t3.project.model.instance", "t3.project.model.model"):
        field = name
        model = dict(existing.get("t3.project.model", {}))
        if value is None:
            raise ValueError("expected unsetting t3.project.model, e.g. sk8r defaults unset t3.project.model")
        model[field] = parsed
        parsed = model
        key = "t3.project.model"
        section, name = "t3.project", "model"
    elif key == "t3.project.model" and value is not None and isinstance(parsed, str):
        instance, separator, model_name = parsed.partition("/")
        if not separator or not instance or not model_name:
            raise ValueError('expected "<instance>/<model>", e.g. claudeAgent/claude-opus-5-5')
        parsed = {"instance": instance, "model": model_name}
    if (
        key == "t3.project.model"
        and value is not None
        and (
            not isinstance(parsed, dict)
            or set(parsed) != {"instance", "model"}
            or not all(isinstance(v, str) and v for v in parsed.values())
        )
    ):
        raise ValueError(
            'expected "<instance>/<model>" or { instance = "<instance>", model = "<model>" }, '
            "e.g. claudeAgent/claude-opus-5-5; set both fields before editing individual fields"
        )
    if key.startswith("choices.") and value is not None:
        if not isinstance(parsed, str):
            parsed = value
        from importlib import resources

        parameters: dict[str, set[str]] = {}
        for resource in resources.files("sk8r").joinpath("presets").iterdir():
            if resource.name.endswith(".toml"):
                for parameter, spec in tomllib.loads(resource.read_text(encoding="utf-8")).get("params", {}).items():
                    parameters.setdefault(parameter, set()).update(spec.get("choices", {}))
        if name not in parameters:
            raise ValueError(f"defaults {key}: unknown parameter; expected one of: {', '.join(sorted(parameters))}")
        choices = parameters[name]
        if choices and (not isinstance(parsed, str) or parsed not in choices):
            raise ValueError(f"defaults {key}: expected one of: {', '.join(sorted(choices))}; e.g. {min(choices)}")
    # Validate the requested key even when unsetting a missing assignment.
    probe: dict[str, Any] = {"schema_version": 1}
    node = probe
    for part in section.split("."):
        node = node.setdefault(part, {})
    node[name] = (
        parsed
        if value is not None
        else (
            {"instance": "agent", "model": "model"}
            if key == "t3.project.model"
            else "local"
            if key == "t3.project.thread_env_mode"
            else BUILTINS.get(key, "")
        )
    )
    validate(probe)
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    current = ""
    insert = len(lines)
    found = False
    templates = template_text().splitlines()
    template_section = ""
    template_line = None
    for line in templates:
        if line.startswith("["):
            template_section = line[1:-1]
        elif template_section == section and line.startswith(f"# {name} = "):
            template_line = line
    initialized = text.startswith("# Your sk8r defaults")
    for i, line in enumerate(lines):
        header = re.fullmatch(r"\s*\[([^]]+)\]\s*(?:#.*)?", line.rstrip("\r\n"))
        if header:
            if current == section:
                insert = i
            current = header[1]
            if current == section:
                found = True
                insert = i + 1
        elif current == section:
            insert = i + 1
            match = re.match(r"(\s*" + re.escape(name) + r"\s*=\s*)", line)
            commented = re.match(r"\s*#\s*" + re.escape(name) + r"\s*=", line)
            if commented and value is not None:
                lines[i] = f"{name} = {literal(parsed)}{newline}"
                break
            if match:
                # TOML comments outside quoted strings survive replacement.
                tail = line[match.end() :].rstrip("\r\n")
                quote = None
                comment = ""
                for j, char in enumerate(tail):
                    if char in "\"'" and (j == 0 or tail[j - 1] != "\\"):
                        quote = None if quote == char else char if quote is None else quote
                    if char == "#" and quote is None:
                        comment = " " + tail[j:]
                        break
                lines[i] = (
                    match[1] + literal(parsed) + comment + newline
                    if value is not None
                    else (template_line + newline if initialized and template_line else "")
                )
                break
    else:
        if value is not None:
            if not found:
                if lines and not lines[-1].endswith("\n"):
                    lines[-1] += newline
                lines.extend([newline, f"[{section}]" + newline])
                insert = len(lines)
            while insert > 0 and not lines[insert - 1].strip():
                insert -= 1
            if insert and not lines[insert - 1].endswith("\n"):
                lines[insert - 1] += newline
            lines.insert(insert, f"{name} = {literal(parsed)}{newline}")
    rendered = "".join(lines)
    if old and not text.endswith("\n"):
        rendered = rendered.rstrip("\r\n")
    new = rendered.encode("utf-8")
    validate(tomllib.loads(new.decode("utf-8")))
    path.parent.mkdir(parents=True, exist_ok=True)
    replace_file(path, old, new)


def template_text() -> str:
    """Return the commented defaults file used by init and unset."""
    text = "# Your sk8r defaults\nschema_version = 1\n"
    for section in ("choices", "pack", "run", "t3", "t3.project", "env.defaults"):
        text += f"\n[{section}]\n"
        if section == "choices":
            text += '# python = "uv"\n# node = "pnpm"\n'
        if section == "env.defaults":
            text += '# DEBUG = "True"\n'
        if section == "t3.project":
            text += "# Written into a T3 project only with sk8r run --t3-defaults\n"
        for key, value in BUILTINS.items():
            if key.rpartition(".")[0] == section:
                example = (
                    {"instance": "claudeAgent", "model": "claude-opus-5-5"}
                    if key.endswith(".model")
                    else "local"
                    if value is None
                    else value
                )
                text += f"# {key.rpartition('.')[2]} = {literal(example)}\n"
    return text


def command(args: Any) -> int:
    """Show, initialize or edit user defaults without a project journal."""
    path = defaults_path()
    if args.defaults_action == "path":
        print(path)
        return 0
    values = load()
    if args.defaults_action == "init":
        if read_regular(path) is not None:
            raise ValueError(f"{path} already exists")
        if not args.yes and not (sys.stdin.isatty() and input("Create defaults? [y/N] ").lower() in ("y", "yes")):
            raise ValueError("confirmation required; use --yes")
        text = template_text()
        path.parent.mkdir(parents=True, exist_ok=True)
        replace_file(path, None, text.encode())
    elif args.defaults_action in ("set", "unset"):
        edit(path, args.key, args.value if args.defaults_action == "set" else None)
    else:
        effective = {
            key: {
                "value": "<configured>" if key.startswith("env.defaults.") else values.get(key, value),
                "source": "user file" if key in values else "built-in",
            }
            for key, value in {**BUILTINS, **values}.items()
        }
        path_source = "flag" if OVERRIDE.get() is not None else "env" if os.environ.get("SK8R_DEFAULTS") else "built-in"
        if os.environ.get("SK8R_T3_SETTINGS"):
            effective["t3.settings"] = {"value": os.environ["SK8R_T3_SETTINGS"], "source": "env"}
        effective["t3.settings"]["value"] = str(Path(effective["t3.settings"]["value"]).expanduser())
        if args.json:
            effective["path"] = {"value": str(path), "source": path_source}
            print(json.dumps(effective))
        else:
            selected_by = {"flag": " (--defaults)", "env": " (SK8R_DEFAULTS)"}.get(path_source, "")
            lines = [f"Defaults file: {path}{selected_by}"]
            for key, setting in effective.items():
                value = setting["value"]
                lines.append(f"{key}: not set" if value is None else f"{key}: {value} ({setting['source']})")
            print("\n".join(lines))
        return 0
    print(path)
    return 0
