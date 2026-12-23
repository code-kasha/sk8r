"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/settings.md
"""

from __future__ import annotations

import json
import tomllib
from typing import Any

from sk8r.core.errors import SetupError


def toml_key(key: str) -> str:
    if key and all(ch.isalnum() or ch in ("_", "-") for ch in key):
        return key
    return json.dumps(key)


def toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(item) for item in value) + "]"
    raise SetupError(f"Unsupported TOML value type: {type(value).__name__}")


def dump_toml(data: dict[str, Any]) -> str:
    lines: list[str] = []
    tables: list[tuple[str, dict[str, Any]]] = []
    for key, val in data.items():
        if isinstance(val, dict):
            tables.append((key, val))
        else:
            lines.append(f"{toml_key(key)} = {toml_value(val)}")

    def emit_table(prefix: str, table: dict[str, Any]) -> None:
        nested: list[tuple[str, dict[str, Any]]] = []
        scalars: list[tuple[str, Any]] = []
        for k, v in table.items():
            if isinstance(v, dict):
                nested.append((f"{prefix}.{toml_key(k)}", v))
            else:
                scalars.append((k, v))
        if scalars or not nested:
            if lines:
                lines.append("")
            lines.append(f"[{prefix}]")
            for k, v in scalars:
                lines.append(f"{toml_key(k)} = {toml_value(v)}")
        for sub_prefix, sub_table in nested:
            emit_table(sub_prefix, sub_table)

    for key, table in tables:
        emit_table(toml_key(key), table)

    rendered = "\n".join(lines) + "\n"
    tomllib.loads(rendered)
    return rendered


def diff_config_dicts(old: dict[str, Any], new: dict[str, Any], prefix: str = "") -> list[str]:
    diffs: list[str] = []
    for key in sorted(set(old.keys()) | set(new.keys())):
        full = f"{prefix}.{key}" if prefix else key
        if key in old and key in new:
            ov, nv = old[key], new[key]
            if isinstance(ov, dict) and isinstance(nv, dict):
                diffs.extend(diff_config_dicts(ov, nv, full))
            elif ov != nv:
                diffs.append(f"{full}: {ov!r} -> {nv!r}")
        elif key in new:
            nv = new[key]
            if isinstance(nv, dict):
                diffs.extend(diff_config_dicts({}, nv, full))
            else:
                diffs.append(f"{full}: (unset) -> {nv!r}")
        else:
            diffs.append(f"{full}: {old[key]!r} -> (removed)")
    return diffs
