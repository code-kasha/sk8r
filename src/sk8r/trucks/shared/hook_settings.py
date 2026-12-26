"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import json
import os
import re
from decimal import Decimal
from typing import Any

from sk8r.core.errors import SetupError

_PLAIN_COMMAND_RE = re.compile(r"[\w.:\\/~-]+")
_INDENT_RE = re.compile(r"^\{\r?\n([ \t]+)\S")
_COMMAND_KEYS = ("command", "command_windows")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("it repeats a key")
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"{value} is not a JSON value")


def _exact_float(value: str) -> float:
    number = float(value)
    if Decimal(repr(number)) != Decimal(value):
        raise ValueError(f"the number {value} can't be rewritten exactly")
    return number


def parse_json_file(raw: bytes, source: str) -> dict[str, Any]:
    try:
        document = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
            parse_float=_exact_float,
        )
    except (ValueError, ArithmeticError, RecursionError) as exc:
        raise SetupError(f"{source} is not usable JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise SetupError(f"{source} must contain a JSON object.")
    return document


def _is_own_command(handler: dict[str, Any], key: str, name: str) -> bool:
    command = handler.get(key)
    if not isinstance(command, str):
        return False
    if "args" not in handler:
        command = command.strip()
        if len(command) > 1 and command[0] == command[-1] == '"':
            command = command[1:-1]
        elif _PLAIN_COMMAND_RE.fullmatch(command) is None:
            return False
        if any(char in command for char in '"$`;&|<>\n'):
            return False
    program = re.split(r"[\\/]", command)[-1]
    return (program.lower() if os.name == "nt" else program) in (name, f"{name}.exe")


def _is_own_handler(handler: dict[str, Any], name: str) -> bool:
    if handler.get("type") != "command":
        return False
    found = [_is_own_command(handler, key, name) for key in _COMMAND_KEYS if key in handler]
    if any(found) and not all(found):
        raise SetupError(f"One hook starts both `{name}` and another program. Split it into two hooks first.")
    return any(found)


def _split_groups(event: str, groups: Any, name: str, source: str) -> tuple[list[Any], list[Any]]:
    if not isinstance(groups, list):
        raise SetupError(f"{source} must contain an array for hooks.{event}.")
    kept: list[Any] = []
    owned: list[Any] = []
    for group in groups:
        handlers = group.get("hooks") if isinstance(group, dict) else None
        if not isinstance(handlers, list) or not all(isinstance(h, dict) for h in handlers):
            raise SetupError(f"{source} contains a malformed hooks.{event} group.")
        others = [handler for handler in handlers if not _is_own_handler(handler, name)]
        if len(others) == len(handlers):
            kept.append(group)
            continue
        owned.append({**group, "hooks": [h for h in handlers if _is_own_handler(h, name)]})
        if others:
            kept.append({**group, "hooks": others})
    return kept, owned


def _render(document: dict[str, Any], existing: bytes | None, source: str) -> bytes:
    before = "" if existing is None else existing.decode("utf-8")
    indent = _INDENT_RE.match(before)
    try:
        text = json.dumps(
            document, ensure_ascii=False, allow_nan=False, indent=indent.group(1) if indent else 2
        )
        rendered = f"{text}\n".encode()
    except (ValueError, RecursionError) as exc:
        raise SetupError(f"{source} can't be rewritten safely: {exc}") from exc
    return rendered.replace(b"\n", b"\r\n") if "\r\n" in before else rendered


def _read_hooks(existing: bytes | None, source: str) -> tuple[dict[str, Any], dict[str, Any]]:
    document = {} if existing is None else parse_json_file(existing, source)
    hooks = document.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise SetupError(f"{source} must contain an object for hooks.")
    return document, hooks


def own_groups(existing: bytes | None, name: str, source: str) -> dict[str, list[Any]]:
    _, hooks = _read_hooks(existing, source)
    found = {event: _split_groups(event, groups, name, source)[1] for event, groups in hooks.items()}
    return {event: groups for event, groups in found.items() if groups}


def merge_hook_groups(
    existing: bytes | None, expected: dict[str, list[dict[str, Any]]], name: str, source: str
) -> bytes:
    document, hooks = _read_hooks(existing, source)
    changed = False
    for event in list(dict.fromkeys((*hooks, *expected))):
        kept, owned = _split_groups(event, hooks.get(event, []), name, source)
        wanted = expected.get(event, [])
        if owned == wanted:
            continue
        changed = True
        if kept or wanted:
            hooks[event] = kept + wanted
        else:
            del hooks[event]
    if existing is not None and not changed:
        return existing
    return _render(document, existing, source)
