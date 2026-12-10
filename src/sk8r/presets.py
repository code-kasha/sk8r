"""Profile presets: data-only templates for ``[run]`` profiles.

A preset is one TOML file in ``sk8r/presets/``, shipped with the package, or in a
repository's own ``.sk8r/presets/`` (a project preset, found first; G1). It
declares named parameters and ``[run]`` profiles in the ``sk8r.toml`` format
with ``{name}`` placeholders. Placeholders are substituted only here, when a
preset is rendered for ``sk8r presets show`` or ``sk8r init``; the rendered
profiles are plain ``sk8r.toml`` data. The reserved program token
``{venv_python}`` is resolved separately when planning and executing commands.

Nothing in this module runs commands or writes files.
"""

from __future__ import annotations

import difflib
import itertools
import os
import re
import tomllib
from dataclasses import dataclass, field, replace
from importlib import resources
from pathlib import Path, PurePosixPath
from typing import Any

from sk8r.config import _NAME, _NAME_RULE, ConfigError, Issue, _join, _type_name, _Validator, parse_config
from sk8r.paths import PathError, resolve_inside, validate_relative

PRESET_VERSION = 1
KINDS = ("path", "port", "text", "prefix")

_PARAM = re.compile(r"^[a-z][a-z0-9_]*$")
_PARAM_RULE = "use lowercase letters, digits and '_', starting with a letter"
_HANDLE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
_PORT = re.compile(r"[1-9][0-9]{0,4}")

Trail = tuple[Any, ...]  # keys and zero-based indexes leading to a value


class PresetError(ConfigError):
    """A preset file is invalid, or it cannot be rendered with the given values."""


@dataclass(frozen=True)
class Inference:
    """Ordered evidence for a parameter value, optionally requiring regular files."""

    choice: str
    paths: tuple[str, ...]
    files_only: bool = False


@dataclass(frozen=True)
class Param:
    """A preset parameter: its kind decides how a value is checked; ``choices`` exist only for ``prefix``."""

    name: str
    kind: str
    default: str
    description: str
    choices: dict[str, tuple[str, ...]]  # only for kind "prefix"
    infer: tuple[Inference, ...] = ()

    def summary(self) -> str:
        """Return ``name=default``, with the allowed choices for a ``prefix`` parameter."""
        text = f"{self.name}={self.default}"
        return f"{text} ({', '.join(self.choices)})" if self.kind == "prefix" else text


@dataclass(frozen=True)
class Preset:
    """A contributed set of run profiles as a template, with the parameters that fill it in."""

    name: str
    description: str
    tags: tuple[str, ...]
    maintainers: tuple[str, ...]
    written_for: dict[str, str]
    detect: tuple[str, ...]  # templates; see detect_paths()
    params: dict[str, Param]
    run: dict[str, Any]  # template; see render()
    origin: str = field(default="sk8r", compare=False)  # "sk8r" (shipped) or "project"
    path: str | None = field(default=None, compare=False)  # a project preset's file, repository-relative

    @property
    def label(self) -> str:
        """How messages refer to this preset."""
        return f"project preset {self.name} ({self.path})" if self.origin == "project" else f"preset {self.name}"

    def values(self, overrides: dict[str, str] | None = None) -> dict[str, str]:
        """Defaults with ``overrides`` applied, every value checked by kind."""
        issues: list[Issue] = []
        values = self._values(overrides, issues)
        if issues:
            raise PresetError(self.label, issues)
        return values

    def _values(self, overrides: dict[str, str] | None, issues: list[Issue]) -> dict[str, str]:
        values = {name: param.default for name, param in self.params.items()}
        for name, value in (overrides or {}).items():
            where = f"--set {name}"
            param = self.params.get(name)
            if param is None:
                issues.append(Issue(where, f"unknown parameter{_suggest(name, self.params)}; {self._parameters()}"))
                continue
            problem = check_value(param, value)
            if problem:
                issues.append(Issue(where, problem))
            else:
                values[name] = value
        return values

    def identify(self, root: Path, overrides: dict[str, str] | None = None) -> dict[str, dict[str, Any]]:
        """Resolve choices with explicit values before ordered manifest evidence."""
        values = self.values(overrides)
        from sk8r.defaults import load

        user = load()
        result: dict[str, dict[str, Any]] = {}
        for name, param in self.params.items():
            source, evidence = ("explicit" if name in (overrides or {}) else "default"), []
            if source != "explicit":
                for rule in param.infer:
                    renderer = _Renderer(self.params, values)
                    paths = _detect_paths(rule.paths, renderer)
                    if all(path_present(root, path, files_only=rule.files_only) for path in paths):
                        values[name], source, evidence = rule.choice, "inferred", list(paths)
                        break
            if source == "default" and "choices." + name in user:
                value = user["choices." + name]
                problem = check_value(param, value)
                if problem:
                    raise PresetError(self.label, [Issue("defaults choices." + name, problem)])
                values[name], source = value, "user-default"
            result[name] = {"value": values[name], "source": source, "evidence": evidence}
        return result

    def preview(self, root: Path, overrides: dict[str, str] | None = None) -> str:
        """Describe choice provenance and the consequences of explicit plain Python."""
        choices = self.identify(root, overrides)
        lines = []
        for name, info in choices.items():
            reason = ("from your defaults" if info["source"] == "user-default" else info["source"]) + (
                " from " + ", ".join(info["evidence"]) if info["evidence"] else ""
            )
            lines.append(f"# {name}={info['value']} ({reason})")
        if choices.get("python", {}).get("value") == "plain":
            values = {k: v["value"] for k, v in choices.items()}
            folder = values.get("backend_dir", values.get("dir", "."))
            if any(
                path_present(root, str(folder) + "/" + f)
                for f in ("requirements.txt", "pyproject.toml", "poetry.lock", "uv.lock")
            ):
                lines.append("# WARNING: plain Python does not install or isolate declared Python dependencies.")
        return "\n".join(lines)

    def _parameters(self) -> str:
        if not self.params:
            return "this preset has no parameters"
        return "parameters: " + ", ".join(param.summary() for param in self.params.values())

    def render(
        self,
        overrides: dict[str, str] | None = None,
        renames: dict[str, str] | None = None,
        *,
        root: Path | None = None,
    ) -> dict[str, Any]:
        """Return the ``[run]`` profiles as plain, validated ``sk8r.toml`` data."""
        issues: list[Issue] = []
        renderer = _Renderer(self.params, self._values(overrides, issues))
        run = renderer.node(self.run, ("run",))
        issues += renderer.issues
        if not issues and root is not None and self.name == "django" and self.origin == "sk8r":
            from sk8r.django_db import MIGRATE, local_database

            directory = validate_relative(renderer.values["dir"])
            root = root.resolve()
            try:
                folder = resolve_inside(root, directory)
            except (OSError, PathError):
                folder = None
            if folder is not None and (db := local_database(folder)) is not None:
                entries = run["dev"].setdefault("setup", [])
                inputs = [source.relative_to(root).as_posix() for source in db.settings]
                inputs.extend(path for entry in entries for path in entry.get("inputs", []))
                prefix = self.params["python"].choices[renderer.values["python"]]
                entries.append(
                    {
                        "description": "Apply Django migrations to local SQLite",
                        "dir": directory.as_posix(),
                        "commands": [[*prefix, *MIGRATE]],
                        "sqlite_database": db.path.relative_to(root).as_posix(),
                        "inputs": list(dict.fromkeys(inputs)),
                    }
                )
        run = _rename(run, renames or {}, issues)
        if not issues:
            issues = _config_issues(run)
        if issues:
            raise PresetError(self.label, issues)
        return _tidy_paths(run)

    def detect_paths(self, overrides: dict[str, str] | None = None) -> tuple[str, ...]:
        """The ``detect`` entries with parameters filled in, normalized."""
        renderer = _Renderer(self.params, self.values(overrides))
        paths = _detect_paths(self.detect, renderer)
        if renderer.issues:
            raise PresetError(self.label, renderer.issues)
        return paths


# Values and placeholders ------------------------------------------------


def _suggest(word: str, candidates: Any) -> str:
    close = difflib.get_close_matches(word, list(candidates), n=1)
    return f" '{word}' (did you mean '{close[0]}'?)" if close else f" '{word}'"


def check_value(param: Param, value: str) -> str | None:
    """Return what is wrong with ``value`` for ``param``, or ``None``."""
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
        return "must not contain control characters"
    if param.kind == "prefix":
        if value not in param.choices:
            return f"'{value}' is not a choice; choices: {', '.join(param.choices)}"
    elif param.kind == "port":
        if not _PORT.fullmatch(value) or int(value) > 65535:
            return f"'{value}' is not a port; use a whole number from 1 to 65535, written as digits"
    elif param.kind == "path":
        try:
            validate_relative(value)
        except PathError as exc:
            return f"'{value}' {exc}"
    elif not value.strip():
        return "must not be empty"
    return None


def parse_template(text: str) -> list[tuple[str, str]]:
    """Split a string into ``("text", ...)`` and ``("param", name)`` parts.

    ``{{`` and ``}}`` are literal braces. Raises ``ValueError`` describing a
    malformed placeholder.
    """
    parts: list[tuple[str, str]] = []
    literal: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if text.startswith(("{{", "}}"), index):
            literal.append(char)
            index += 2
        elif char == "{":
            end = text.find("}", index)
            if end == -1:
                raise ValueError("has '{' without a closing '}'; write '{{' for a literal brace")
            name = text[index + 1 : end]
            if not _PARAM.match(name):
                raise ValueError(
                    f"has a malformed placeholder '{{{name}}}'; placeholders look like '{{port}}', "
                    "and literal braces are written '{{' and '}}'"
                )
            if literal:
                parts.append(("text", "".join(literal)))
                literal = []
            parts.append(("param", name))
            index = end + 1
        elif char == "}":
            raise ValueError("has '}' without an opening '{'; write '}}' for a literal brace")
        else:
            literal.append(char)
            index += 1
    if literal:
        parts.append(("text", "".join(literal)))
    return parts


def _location(path: Trail) -> str:
    text = ""
    for part in path:
        text = f"{text}[{part + 1}]" if isinstance(part, int) else _join(text, part)
    return text


def _is_command(path: Trail) -> bool:
    """Whether ``path`` leads to one command: an array of arguments."""
    if len(path) < 2 or not isinstance(path[-1], int) or path[0] != "run":
        return False
    rest = path[2:-1]  # after "run" and the profile name, before the command index
    in_tab = len(rest) == 3 and rest[0] == "tabs" and isinstance(rest[1], int) and rest[2] == "commands"
    in_variant = len(rest) == 4 and rest[0] == "variants" and rest[2] == "replace"
    in_setup = len(rest) == 3 and rest[0] == "setup" and isinstance(rest[1], int) and rest[2] == "commands"
    return in_tab or in_variant or in_setup


class _Renderer:
    """Substitutes parameter values, collecting every problem with its location."""

    def __init__(self, params: dict[str, Param], values: dict[str, str], *, all_setup: bool = False) -> None:
        self.all_setup = all_setup
        self.params = params
        self.values = values
        self.issues: list[Issue] = []
        self.used: set[str] = set()

    def node(self, value: Any, path: Trail) -> Any:
        if isinstance(value, dict):
            rendered = {key: self.node(item, (*path, key)) for key, item in value.items()}
            if len(path) == 2 and path[0] == "run" and rendered.get("setup") == []:
                del rendered["setup"]
            return rendered
        if isinstance(value, list):
            command = _is_command(path)
            result: list[Any] = []
            for index, item in enumerate(value):
                if len(path) == 3 and path[0] == "run" and path[2] == "setup" and isinstance(item, dict):
                    when = item.get("when", {})
                    self.used.update(when)
                    if not self.all_setup and not all(self.values[key] == choice for key, choice in when.items()):
                        continue
                    item = {key: entry for key, entry in item.items() if key != "when"}
                prefix = self._whole_prefix(item) if command else None
                if prefix is not None:
                    self.used.add(prefix.name)
                    result.extend(prefix.choices[self.values[prefix.name]])
                else:
                    result.append(self.node(item, (*path, index)))
            return result
        if isinstance(value, str):
            return self.string(value, path)
        return value

    def _whole_prefix(self, item: Any) -> Param | None:
        if not isinstance(item, str):
            return None
        try:
            parts = parse_template(item)
        except ValueError:
            return None  # reported by string()
        if len(parts) == 1 and parts[0][0] == "param":
            param = self.params.get(parts[0][1])
            if param is not None and param.kind == "prefix":
                return param
        return None

    def string(self, text: str, path: Trail) -> str:
        if "defaults" in path and "env" in path:
            return text
        where = _location(path)
        try:
            parts = parse_template(text)
        except ValueError as exc:
            self.issues.append(Issue(where, str(exc)))
            return text
        result: list[str] = []
        for kind, content in parts:
            if kind == "text":
                result.append(content)
                continue
            param = self.params.get(content)
            if param is None:
                declared = ", ".join(self.params) or "none"
                self.issues.append(
                    Issue(where, f"uses the undeclared parameter{_suggest(content, self.params)}; declared: {declared}")
                )
                continue
            self.used.add(content)
            if param.kind == "prefix":
                self.issues.append(
                    Issue(
                        where,
                        f"the prefix parameter '{content}' must be a whole argument of a command, "
                        f'e.g. ["{{{content}}}", "dev"]; it cannot be part of a larger string or used outside commands',
                    )
                )
                continue
            result.append(self.values[content])
        return "".join(result)


def _rename(run: dict[str, Any], renames: dict[str, str], issues: list[Issue]) -> dict[str, Any]:
    for old, new in renames.items():
        where = f"--rename {old}={new}"
        if old not in run:
            issues.append(
                Issue(where, f"the preset has no profile{_suggest(old, run)}; its profiles: {', '.join(run)}")
            )
        if not _NAME.match(new):
            issues.append(Issue(where, f"'{new}' is not a valid profile name; {_NAME_RULE}"))
    result: dict[str, Any] = {}
    for name, profile in run.items():
        new = renames.get(name, name)
        if new in result:
            issues.append(Issue(f"--rename {name}={new}", f"two profiles would be named '{new}'"))
        result[new] = profile
    return result


def _tidy_paths(run: dict[str, Any]) -> dict[str, Any]:
    """Write validated paths in their normal form: ``./package.json`` becomes ``package.json``."""
    for profile in run.values():
        if "requires" in profile:
            profile["requires"] = [str(validate_relative(path)) for path in profile["requires"]]
        for tab in profile["tabs"]:
            if "dir" in tab:
                tab["dir"] = str(validate_relative(tab["dir"]))
        env = profile.get("env")
        if isinstance(env, dict):
            for field in ("file", "example"):
                if isinstance(env.get(field), str):
                    env[field] = str(validate_relative(env[field]))
    return run


def _config_issues(run: dict[str, Any]) -> list[Issue]:
    """Check rendered profiles with the ``sk8r.toml`` validator."""
    try:
        parse_config({"schema_version": 1, "project": {"name": "preset"}, "run": run}, source=Path("sk8r.toml"))
    except ConfigError as exc:
        return exc.issues
    return []


ALTERNATIVES = " | "


def _detect_paths(templates: tuple[str, ...], renderer: _Renderer) -> tuple[str, ...]:
    """Render detect entries; ``a | b`` matches when either exists (G4).

    A path may use ``*`` in its last part and in at most one folder, e.g. ``frontend/apps/*/app.json``.
    """
    paths: list[str] = []
    for index, template in enumerate(templates):
        path: Trail = ("preset", "detect", index)
        before = len(renderer.issues)
        rendered = renderer.string(template, path)
        if len(renderer.issues) > before:
            continue
        alternatives: list[str] = []
        for option in (part.strip() for part in rendered.split("|")):
            try:
                relative = validate_relative(option)
            except PathError as exc:
                renderer.issues.append(Issue(_location(path), f"'{option}' {exc}"))
                break
            if sum("*" in part for part in relative.parts[:-1]) > 1:
                renderer.issues.append(
                    Issue(
                        _location(path),
                        f"'{option}' may use '*' in one folder and the last part only, e.g. 'frontend/apps/*/app.*'",
                    )
                )
                break
            alternatives.append(str(relative))
        else:
            paths.append(ALTERNATIVES.join(alternatives))
    return tuple(paths)


# The preset file schema -------------------------------------------------


class _PresetValidator(_Validator):
    def __init__(self) -> None:
        super().__init__(None)

    def string_list(self, value: Any, location: str, *, allow_empty_list: bool = True) -> tuple[str, ...] | None:
        if not isinstance(value, list):
            self.problem(location, f"must be an array of strings, not {_type_name(value)}")
            return None
        if not value and not allow_empty_list:
            self.problem(location, "must not be empty")
            return None
        result = [
            self.string(item, f"{location}[{index}]", allow_empty=False) for index, item in enumerate(value, start=1)
        ]
        valid = tuple(item for item in result if item is not None)
        return valid if len(valid) == len(result) else None

    def preset(self, data: dict[str, Any], stem: str) -> Preset | None:
        version = data.get("preset_version")
        if isinstance(version, int) and not isinstance(version, bool) and version != PRESET_VERSION:
            self.problem("preset_version", f"unsupported version {version}; this sk8r reads version {PRESET_VERSION}")
            return None
        self.keys(data, "", ("preset_version", "preset", "params", "run"), ("preset_version", "preset", "run"))
        if "preset_version" in data and (isinstance(version, bool) or not isinstance(version, int)):
            self.problem("preset_version", f"must be an integer, not {_type_name(version)}")

        meta = self.meta(data["preset"], stem) if "preset" in data else None

        before = len(self.issues)
        params = self.params(data["params"]) if "params" in data else {}
        params_ok = len(self.issues) == before

        run = self.table(data["run"], "run") if "run" in data else None
        if run is not None and not run:
            self.problem("run", "must define at least one profile")
            run = None

        detect = meta["detect"] if meta is not None else None
        if params_ok and run is not None:
            self.conditions(params, run)
            if not self.issues:
                self.templates(params, run, detect or ())
        if self.issues or meta is None or run is None:
            return None
        preset = Preset(params=params, run=run, **meta)
        self.every_choice(preset)
        return None if self.issues else preset

    def meta(self, value: Any, stem: str) -> dict[str, Any] | None:
        table = self.table(value, "preset")
        if table is None:
            return None
        fields = ("name", "description", "tags", "maintainers", "written_for", "detect")
        if "tested_with" in table:
            # Reserved for recorded real launches; not part of this format version.
            self.problem(
                "preset.tested_with",
                "unknown key; did you mean 'written_for'? It names the tool versions the commands were written for",
            )
        self.keys({key: item for key, item in table.items() if key != "tested_with"}, "preset", fields, fields)
        before = len(self.issues)

        name = self.name(table["name"], "preset.name") if "name" in table else None
        if name is not None and name != stem:
            self.problem("preset.name", f"'{name}' must match the file name '{stem}.toml'")
        description = (
            self.string(table["description"], "preset.description", allow_empty=False)
            if "description" in table
            else None
        )
        tags = self.string_list(table["tags"], "preset.tags") if "tags" in table else None

        maintainers = None
        if "maintainers" in table:
            maintainers = self.string_list(table["maintainers"], "preset.maintainers", allow_empty_list=False)
            for index, handle in enumerate(maintainers or (), start=1):
                where = f"preset.maintainers[{index}]"
                if "@" in handle:
                    self.problem(where, f"'{handle}' must be a GitHub handle without '@', never an email address")
                elif not _HANDLE.match(handle):
                    self.problem(where, f"'{handle}' is not a GitHub handle; use letters, digits and single hyphens")

        tested: dict[str, str] | None = None
        if "written_for" in table:
            tested_table = self.table(table["written_for"], "preset.written_for")
            if tested_table is not None:
                if not tested_table:
                    self.problem("preset.written_for", 'must name at least one tool and version, e.g. django = "5.2"')
                tested = {}
                for tool, tool_version in tested_table.items():
                    text = self.string(tool_version, _join("preset.written_for", tool), allow_empty=False)
                    if text is not None:
                        tested[tool] = text

        detect = (
            self.string_list(table["detect"], "preset.detect", allow_empty_list=False) if "detect" in table else None
        )
        if len(self.issues) > before:
            return None
        return {
            "name": name,
            "description": description,
            "tags": tags,
            "maintainers": maintainers,
            "written_for": tested,
            "detect": detect,
        }

    def params(self, value: Any) -> dict[str, Param]:
        table = self.table(value, "params")
        result: dict[str, Param] = {}
        for name, item in (table or {}).items():
            where = _join("params", name)
            if not _PARAM.match(name):
                self.problem(where, f"'{name}' is not a valid parameter name; {_PARAM_RULE}")
            param = self.param(name, item, where)
            if param is not None:
                result[name] = param
        return result

    def param(self, name: str, value: Any, where: str) -> Param | None:
        table = self.table(value, where)
        if table is None:
            return None
        self.keys(
            table, where, ("kind", "default", "description", "choices", "infer"), ("kind", "default", "description")
        )
        before = len(self.issues)
        kind = self.string(table["kind"], _join(where, "kind")) if "kind" in table else None
        if kind is not None and kind not in KINDS:
            close = difflib.get_close_matches(kind, KINDS, n=1)
            hint = f"did you mean '{close[0]}'?" if close else f"use one of: {', '.join(KINDS)}"
            self.problem(_join(where, "kind"), f"unknown kind '{kind}'; {hint}")
            kind = None
        default = self.string(table["default"], _join(where, "default")) if "default" in table else None
        description = (
            self.string(table["description"], _join(where, "description"), allow_empty=False)
            if "description" in table
            else None
        )

        choices: dict[str, tuple[str, ...]] = {}
        if kind == "prefix":
            if "choices" not in table:
                self.problem(
                    _join(where, "choices"),
                    'is required for kind "prefix", e.g. choices = { uv = ["uv", "run"], plain = [] }',
                )
            else:
                choices_table = self.table(table["choices"], _join(where, "choices"))
                if choices_table is not None and not choices_table:
                    self.problem(_join(where, "choices"), "must offer at least one choice")
                for choice, arguments in (choices_table or {}).items():
                    choice_where = _join(_join(where, "choices"), choice)
                    if not _NAME.match(choice):
                        self.problem(choice_where, f"'{choice}' is not a valid choice name; {_NAME_RULE}")
                    if not isinstance(arguments, list) or not all(isinstance(argument, str) for argument in arguments):
                        self.problem(choice_where, 'must be an array of arguments, e.g. ["uv", "run"] or []')
                        continue
                    choices[choice] = tuple(arguments)
        elif kind is not None and "choices" in table:
            self.problem(_join(where, "choices"), 'is only allowed for kind "prefix"')

        if len(self.issues) > before or kind is None or default is None or description is None:
            return None
        param = Param(name, kind, default, description, choices)
        infer = []
        rules = table.get("infer", [])
        if not isinstance(rules, list) or ("infer" in table and kind not in ("prefix", "path")):
            self.problem(where + ".infer", "must be an array for a prefix or path parameter")
            rules = []
        for rule in rules:
            if not isinstance(rule, dict):
                self.problem(where + ".infer", "must contain tables")
                continue
            self.keys(rule, where + ".infer", ("choice", "exists", "files"), ("choice",))
            if ("exists" in rule) == ("files" in rule):
                self.problem(where + ".infer", "must specify exactly one of 'exists' or 'files'")
                continue
            evidence = "files" if "files" in rule else "exists"
            choice = rule.get("choice")
            paths = self.string_list(rule[evidence], f"{where}.infer.{evidence}", allow_empty_list=False)
            problem = check_value(param, choice) if isinstance(choice, str) else "must be a string"
            if problem:
                self.problem(where + ".infer.choice", problem)
            elif isinstance(choice, str) and paths:
                infer.append(Inference(choice, paths, files_only=evidence == "files"))
        problem = check_value(param, default)
        if problem:
            self.problem(_join(where, "default"), problem)
            return None
        return replace(param, infer=tuple(infer))

    def conditions(self, params: dict[str, Param], run: dict[str, Any]) -> None:
        """Validate preset-only conditions before rendering any choice."""
        for name, profile in run.items():
            if not isinstance(profile, dict) or not isinstance(profile.get("setup"), list):
                continue
            for index, entry in enumerate(profile["setup"], start=1):
                if not isinstance(entry, dict):
                    continue
                where = f"run.{name}.setup[{index}]"
                self.keys(
                    entry,
                    where,
                    ("when", "description", "dir", "commands", "ready", "inputs"),
                    ("description", "commands"),
                )
                if "when" not in entry:
                    continue
                when = self.table(entry["when"], where + ".when")
                if when is None:
                    continue
                for key, choice in when.items():
                    param = params.get(key)
                    location = where + ".when." + key
                    if param is None:
                        self.problem(location, "must name an existing prefix parameter")
                    elif param.kind != "prefix":
                        self.problem(location, "must name a prefix parameter")
                    elif not isinstance(choice, str) or choice not in param.choices:
                        self.problem(location, f"must be one of: {', '.join(param.choices)}")

    def templates(self, params: dict[str, Param], run: dict[str, Any], detect: tuple[str, ...]) -> None:
        """Check every placeholder, independent of the values chosen."""
        renderer = _Renderer(params, {name: param.default for name, param in params.items()}, all_setup=True)
        renderer.node(run, ("run",))
        _detect_paths(detect, renderer)
        for param in params.values():
            for rule in param.infer:
                _detect_paths(rule.paths, renderer)
        self.issues += renderer.issues
        for name in params:
            if name not in renderer.used:
                self.problem(_join("params", name), "is declared but never used in [run] or detect")

    def every_choice(self, preset: Preset) -> None:
        """Render with the defaults and every prefix choice; each must be valid settings."""
        prefixes = [param for param in preset.params.values() if param.kind == "prefix"]
        seen: set[tuple[str, str]] = set()
        for combination in itertools.product(*(param.choices for param in prefixes)):
            chosen = dict(zip((param.name for param in prefixes), combination))
            values = {name: param.default for name, param in preset.params.items()} | chosen
            run = _Renderer(preset.params, values).node(preset.run, ("run",))
            changed = [f"{name}={choice}" for name, choice in chosen.items() if choice != preset.params[name].default]
            note = f" (rendered with {', '.join(changed)})" if changed else ""
            for issue in _config_issues(run):
                if (issue.location, issue.message) not in seen:
                    seen.add((issue.location, issue.message))
                    self.problem(issue.location, issue.message + note)


def parse_preset(data: dict[str, Any], *, stem: str, source: Path | str) -> Preset:
    """Validate already-parsed preset data; ``stem`` is the file name without ``.toml``."""
    validator = _PresetValidator()
    preset = validator.preset(data, stem)
    if validator.issues or preset is None:
        raise PresetError(source, validator.issues)
    return preset


def parse_preset_text(text: str, *, stem: str, source: Path | str | None = None) -> Preset:
    """Parse and validate a preset from TOML text; ``stem`` is the file name without ``.toml``.

    Raises:
        PresetError: The text is not valid TOML or not a valid preset.
    """
    source = source if source is not None else f"preset {stem}"
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise PresetError(source, [Issue("", f"is not valid TOML: {exc}")]) from exc
    return parse_preset(data, stem=stem, source=source)


# The shipped catalogue --------------------------------------------------


def _catalogue() -> Any:
    return resources.files("sk8r").joinpath("presets")


PROJECT_PRESETS = PurePosixPath(".sk8r/presets")


def project_preset_files(root: Path | None) -> dict[str, Path]:
    """A repository's own presets, ``.sk8r/presets/<name>.toml``, by name; links are ignored."""
    if root is None:
        return {}
    try:
        folder = resolve_inside(root, PROJECT_PRESETS)
        if not folder.is_dir():
            return {}
        return {
            entry.name[: -len(".toml")]: entry
            for entry in sorted(folder.iterdir())
            if entry.name.endswith(".toml") and entry.is_file() and not entry.is_symlink()
        }
    except (PathError, OSError):
        return {}


def _shipped_names() -> list[str]:
    return sorted(
        entry.name[: -len(".toml")]
        for entry in _catalogue().iterdir()
        if entry.name.endswith(".toml") and entry.is_file()
    )


def preset_names(root: Path | None = None) -> list[str]:
    """Return the names of the presets shipped with sk8r and, given ``root``, the project's own, sorted."""
    return sorted({*_shipped_names(), *project_preset_files(root)})


def load_preset(name: str, root: Path | None = None) -> Preset:
    """Load one preset by name: the project's own (``.sk8r/presets/``) first, then sk8r's.

    Raises:
        PresetError: No preset has that name (the message suggests a close one), or its file is unreadable or invalid.
    """
    project = project_preset_files(root)
    if name in project and root is not None:
        from sk8r.safewrite import SafeWriteError, read_regular

        relative = str(PROJECT_PRESETS / f"{name}.toml")
        try:
            raw = read_regular(project[name])
            text = (raw or b"").decode("utf-8")
        except (SafeWriteError, UnicodeDecodeError) as exc:
            raise PresetError(relative, [Issue("", f"cannot be read: {exc}")]) from exc
        return replace(parse_preset_text(text, stem=name, source=relative), origin="project", path=relative)
    names = preset_names(root)
    if name not in names:
        raise PresetError(
            "presets", [Issue("", f"no preset named{_suggest(name, names)}; available: {', '.join(names)}")]
        )
    try:
        text = _catalogue().joinpath(f"{name}.toml").read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise PresetError(f"preset {name}", [Issue("", f"cannot be read: {exc}")]) from exc
    return parse_preset_text(text, stem=name)


def load_presets(root: Path | None = None) -> list[Preset]:
    """Load every preset, in name order; a project preset replaces a shipped one of the same name."""
    return [load_preset(name, root) for name in preset_names(root)]


def select_preset(selection: str, root: Path | None = None) -> Preset:
    """Resolve a CLI name or a one-based number from the repository's preset list.

    An exact name wins, so a project preset whose name is all digits (allowed by the name rule) is still
    reachable by name, and a detected preset's name always resolves to itself.
    """
    if not selection.isdecimal() or selection in preset_names(root):
        return load_preset(selection, root)
    presets = load_presets(root)
    try:
        number = int(selection)
    except ValueError:
        number = 0  # Too many decimal digits for Python's integer conversion.
    if 1 <= number <= len(presets):
        return presets[number - 1]
    raise PresetError(
        "presets", [Issue("", f"no preset number {selection}; choose 1-{len(presets)} or a name (sk8r presets list)")]
    )


MARKER = re.compile(r"^# Added by (sk8r init .*?)\r?$", re.MULTILINE)


def parse_marker(command: str) -> tuple[str, dict[str, str], dict[str, str]]:
    """Read ``sk8r init --preset <name> --set k=v --rename a=b`` back into name, values and renames."""
    import shlex

    words = shlex.split(command)
    name, values, renames = "", {}, {}
    for index in range(2, len(words) - 1, 2):
        flag, value = words[index : index + 2]
        if flag == "--preset":
            name = value
        elif flag in ("--set", "--rename") and "=" in value:
            key, val = value.split("=", 1)
            (values if flag == "--set" else renames)[key] = val
    return name, values, renames


@dataclass(frozen=True)
class Drift:
    """A profile in ``sk8r.toml`` that differs from what its project preset renders (G1)."""

    profile: str
    preset: str
    path: str
    keys: tuple[str, ...]  # the profile's top-level keys that differ; empty when the preset is invalid
    problem: str | None = None


def preset_drift(root: Path, config_text: str) -> list[Drift]:
    """Compare each profile ``sk8r init`` added from a project preset with that preset today.

    Only project presets are compared: they are the repository's own source of truth, while a
    shipped preset changing with a sk8r upgrade is not a fault in the repository.
    """
    project = project_preset_files(root)
    if not project:
        return []
    run = tomllib.loads(config_text).get("run", {})
    result: list[Drift] = []
    for match in MARKER.finditer(config_text):
        name, values, renames = parse_marker(match[1])
        if name not in project:
            continue
        path = str(PROJECT_PRESETS / f"{name}.toml")
        try:
            rendered = load_preset(name, root).render(values, renames)
        except PresetError as exc:
            result.append(Drift("", name, path, (), exc.describe()))
            continue
        for profile, expected in rendered.items():
            actual = run.get(profile)
            if actual != expected:
                current = actual if isinstance(actual, dict) else {}
                keys = tuple(sorted(k for k in {*expected, *current} if expected.get(k) != current.get(k)))
                result.append(Drift(profile, name, path, keys or ("(missing)",)))
    return result


# Detection --------------------------------------------------------------


@dataclass(frozen=True)
class Detection:
    """A preset with the detect paths that exist in a repository and those that do not."""

    preset: Preset
    found: tuple[str, ...]
    missing: tuple[str, ...]

    @property
    def full(self) -> bool:
        """Whether every detect path was found."""
        return not self.missing


def _wildcard(part: str) -> re.Pattern[str]:
    return re.compile(".*".join(re.escape(piece) for piece in part.split("*")), re.DOTALL)


def path_present(root: Path, pattern: str, *, files_only: bool = False) -> bool:
    """Whether a repository-relative path exists.

    ``*`` matches within a name, in the last part and in at most one folder (``apps/*/app.json``);
    ``a | b`` is present when either is. Read-only. Anything unsafe, unreadable or leading
    outside the repository counts as absent. ``files_only`` requires a regular file.
    """
    if ALTERNATIVES.strip() in pattern:
        return any(
            path_present(root, option.strip(), files_only=files_only) for option in pattern.split(ALTERNATIVES.strip())
        )
    try:
        relative = validate_relative(pattern)
        folders = [index for index, part in enumerate(relative.parts[:-1]) if "*" in part]
        if len(folders) > 1:
            return False
        if folders:
            index = folders[0]
            base = PurePosixPath(*relative.parts[:index]) if index else PurePosixPath(".")
            rest = PurePosixPath(*relative.parts[index + 1 :])
            matcher = _wildcard(relative.parts[index])
            with os.scandir(resolve_inside(root, base)) as entries:
                names = sorted(e.name for e in entries if matcher.fullmatch(e.name) and e.is_dir(follow_symlinks=False))
            return any(path_present(root, str(base / name / rest), files_only=files_only) for name in names)
        if "*" not in relative.name:
            if "*" in pattern:
                return False
            path = resolve_inside(root, relative)
            return path.is_file() if files_only else path.exists()
        folder = resolve_inside(root, relative.parent)
        matcher = _wildcard(relative.name)
        with os.scandir(folder) as entries:
            return any(
                matcher.fullmatch(entry.name) and (not files_only or entry.is_file(follow_symlinks=False))
                for entry in entries
            )
    except (PathError, OSError):
        return False


def detect(root: Path, presets: list[Preset]) -> list[Detection]:
    """Compare each preset's ``detect`` paths (with default values) to the repository.

    Returns presets with at least one path present: full matches first, then
    partial matches by how much was found.
    """
    results: list[Detection] = []
    for preset in presets:
        paths = preset.detect_paths()
        found = tuple(path for path in paths if path_present(root, path))
        if found:
            results.append(Detection(preset, found, tuple(path for path in paths if path not in found)))
    results.sort(
        key=lambda item: (not item.full, -len(item.found) / (len(item.found) + len(item.missing)), item.preset.name)
    )
    return results
