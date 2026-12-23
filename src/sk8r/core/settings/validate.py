"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/settings.md
"""

from __future__ import annotations

import difflib
import re
import tomllib
from pathlib import Path
from typing import Any

from sk8r.core.errors import SettingsError, UnsafePathError
from sk8r.core.messages import MessageCatalogue
from sk8r.core.paths import validate_glob_pattern, validate_relative_path
from sk8r.core.settings.models import SUPPORTED_SCHEMA_VERSION, SettingSpec, type_label

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def validate_setting_value(spec: SettingSpec, value: Any) -> str | None:
    kind = spec.kind
    if kind == "bool":
        if not isinstance(value, bool):
            return f"should be `true` or `false`, not {type_label(value)}"
    elif kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            return f"should be a whole number, not {type_label(value)}"
        if spec.min_value is not None and value < spec.min_value:
            return f"should be at least {spec.min_value}"
        if spec.max_value is not None and value > spec.max_value:
            return f"should be at most {spec.max_value}"
    elif kind in ("str", "name", "choice", "path", "pattern"):
        if not isinstance(value, str):
            return f"should be text, not {type_label(value)}"
        if not spec.allow_empty and not value.strip():
            return "is empty"
        if spec.single_line and ("\n" in value or "\r" in value):
            return "should fit on one line"
        if kind == "name" and value and not _NAME_RE.match(value):
            return (
                f"`{value}` can't be a name here: use letters, digits, `-` and `_`, "
                "starting with a letter or digit"
            )
        if kind == "choice" and value not in spec.choices:
            allowed = ", ".join(f"`{c}`" for c in spec.choices)
            return f"should be one of {allowed}"
        if kind == "path" and (value or not spec.allow_empty):
            try:
                validate_relative_path(value)
            except UnsafePathError as exc:
                return str(exc)
        if kind == "pattern" and (value or not spec.allow_empty):
            try:
                validate_glob_pattern(value)
            except UnsafePathError as exc:
                return str(exc)
    elif kind == "list_str":
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            return f"should be a list of text values, not {type_label(value)}"
        seen: set[str] = set()
        for item in value:
            if item in seen:
                return f"lists `{item}` twice"
            seen.add(item)
    else:
        return f"has unsupported setting type `{kind}`"

    return spec.validator(value) if spec.validator is not None else None


def read_toml_file(path: Path, catalogue: MessageCatalogue) -> dict[str, Any]:
    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        raise SettingsError(catalogue.render("core.05c", file=str(path), error=str(exc)), message_id="core.05c") from exc
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SettingsError(catalogue.render("core.05d", file=str(path), error=str(exc)), message_id="core.05d") from exc
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(catalogue.render("core.05e", file=str(path), error=str(exc)), message_id="core.05e") from exc
    if not isinstance(data, dict):
        raise SettingsError(f"sk8r: `{path}` should be a TOML table.", message_id="core.05e")
    return data


def _unknown_key_problem(catalogue: MessageCatalogue, label: str, unknown: str, candidates: list[str]) -> str:
    matches = difflib.get_close_matches(unknown, candidates, n=1)
    if matches:
        return f"`{label}`: " + catalogue.render("core.06b.did_you_mean", suggestion=matches[0])
    return f"`{label}`: " + catalogue.render("core.06b.expected", allowed=", ".join(candidates))


def _validate_messages_section(
    catalogue: MessageCatalogue,
    raw_value: Any,
    allow_messages: bool,
) -> tuple[dict[str, str], list[str]]:
    overrides: dict[str, str] = {}
    problems: list[str] = []
    if not allow_messages:
        problems.append("`messages`: message wording overrides belong in your own defaults, not in a project file")
        return overrides, problems
    if not isinstance(raw_value, dict):
        problems.append(f"`messages`: should be a table, not {type_label(raw_value)}")
        return overrides, problems
    for msg_id, msg_text in raw_value.items():
        if not isinstance(msg_text, str):
            problems.append(f"`messages.{msg_id}`: should be text, not {type_label(msg_text)}")
        elif not catalogue.has(msg_id):
            matches = difflib.get_close_matches(msg_id, catalogue.known_ids(), n=1)
            if matches:
                problems.append(f"`messages.{msg_id}`: isn't a message sk8r knows; did you mean `{matches[0]}`?")
            else:
                problems.append(f"`messages.{msg_id}`: isn't a message sk8r knows")
        else:
            overrides[msg_id] = msg_text
    return overrides, problems


def validate_document(
    specs: dict[str, dict[str, SettingSpec]],
    catalogue: MessageCatalogue,
    data: dict[str, Any],
    *,
    allow_messages: bool,
) -> tuple[dict[str, dict[str, Any]], dict[str, str], list[str]]:
    problems: list[str] = []
    parsed_sections: dict[str, dict[str, Any]] = {}
    message_overrides: dict[str, str] = {}

    if "schema_version" in data:
        version = data["schema_version"]
        if isinstance(version, bool) or not isinstance(version, int):
            problems.append(f"`schema_version`: should be a whole number, not {type_label(version)}")
        elif version > SUPPORTED_SCHEMA_VERSION:
            problems.append(catalogue.render("core.05f", version=version, supported=SUPPORTED_SCHEMA_VERSION))
        elif version < 1:
            problems.append(f"`schema_version`: should be {SUPPORTED_SCHEMA_VERSION}")

    known_sections = sorted(set(specs.keys()) | ({"messages"} if allow_messages else set()))

    for top_key, raw_value in data.items():
        if top_key == "schema_version":
            continue
        if top_key == "messages":
            overrides, msg_problems = _validate_messages_section(catalogue, raw_value, allow_messages)
            message_overrides.update(overrides)
            problems.extend(msg_problems)
            continue
        if (
            not allow_messages
            and top_key in {"agents", "teammates"}
            and top_key not in specs
            and isinstance(raw_value, dict)
        ):
            continue
        if top_key not in specs:
            problems.append(_unknown_key_problem(catalogue, top_key, top_key, known_sections))
            continue
        if not isinstance(raw_value, dict):
            problems.append(f"`{top_key}`: should be a table, not {type_label(raw_value)}")
            continue

        section_specs = specs[top_key]
        section_values: dict[str, Any] = {}
        for key, value in raw_value.items():
            if key not in section_specs:
                problems.append(_unknown_key_problem(catalogue, f"{top_key}.{key}", key, sorted(section_specs.keys())))
                continue
            err = validate_setting_value(section_specs[key], value)
            if err is not None:
                problems.append(f"`{top_key}.{key}`: {err}")
            else:
                section_values[key] = value
        parsed_sections[top_key] = section_values

    return parsed_sections, message_overrides, problems
