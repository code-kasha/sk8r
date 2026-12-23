"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse
import dataclasses
import importlib.metadata
import json
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sk8r.cli.extensions.guard import run_contained, trusted_search_paths
from sk8r.cli.extensions.loader import (
    EXTENSION_ENTRY_POINT_GROUP,
    discover_extension_entry_points,
    dispatch_after_action,
    enforce_before_action,
)
from sk8r.cli.format import emit_output
from sk8r.cli.models import EXIT_ERROR, EXIT_OK
from sk8r.core.errors import ExtensionError, Sk8rError
from sk8r.core.project import Project


def _to_json_value(value: Any, _seen: set[int] | None = None) -> Any:
    if value is None:
        return None
    if isinstance(value, bool):
        return bool(value)
    if isinstance(value, int):
        return int.__int__(value)
    if isinstance(value, str):
        return str.__str__(value)
    if isinstance(value, float):
        raw_float = float.__float__(value)
        if not math.isfinite(raw_float):
            raise ExtensionError(
                "sk8r: extension command returned a non-finite float (NaN/Infinity)."
            )
        return raw_float
    if isinstance(value, Path):
        return str.__str__(str(value))
    seen = set() if _seen is None else _seen
    if isinstance(value, (dict, list, tuple, set, frozenset)) or (
        dataclasses.is_dataclass(value) and not isinstance(value, type)
    ):
        obj_id = id(value)
        if obj_id in seen:
            raise ExtensionError("sk8r: extension command returned a cyclic data structure.")
        seen.add(obj_id)
        try:
            if isinstance(value, dict):
                out: dict[str, Any] = {}
                for k, v in value.items():
                    key = str.__str__(k) if isinstance(k, str) else str.__str__(str(k))
                    if key in out:
                        raise ExtensionError(
                            f"sk8r: extension command returned duplicate JSON object key `{key}`."
                        )
                    out[key] = _to_json_value(v, seen)
                return out
            if isinstance(value, (list, tuple, set, frozenset)):
                return [_to_json_value(item, seen) for item in value]
            return {
                f.name: _to_json_value(getattr(value, f.name), seen)
                for f in dataclasses.fields(value)
            }
        finally:
            seen.remove(obj_id)
    return str.__str__(str(value))


def _format_command_result_lines(command_name: str, json_result: Any) -> list[str]:
    if json_result is None:
        return [f"Command `{command_name}` completed."]
    if isinstance(json_result, str):
        return json_result.splitlines() or [""]
    if isinstance(json_result, list) and all(isinstance(item, str) for item in json_result):
        return list(json_result) or [""]
    return [json.dumps(json_result, ensure_ascii=True, allow_nan=False)]


def ext_list_to_dict(
    project: Project,
    available: Sequence[importlib.metadata.EntryPoint],
) -> dict[str, Any]:
    conn = project.connection
    loaded_items: list[dict[str, Any]] = []
    all_cmds, all_checks = conn.commands(), conn.checks()
    all_steps, all_guides = conn.setup_steps(), conn.guide_topics()
    for ext_name in conn.extensions():
        loaded_items.append(
            {
                "name": ext_name,
                "commands": [
                    {"name": c.name, "summary": c.summary, "options": list(c.options)}
                    for c in all_cmds
                    if c.owner == ext_name
                ],
                "checks": [
                    {"code": chk.code, "title": chk.title}
                    for chk in all_checks
                    if chk.owner == ext_name
                ],
                "setup_steps": [
                    {"step_id": s.step_id, "title": s.title}
                    for s in all_steps
                    if s.owner == ext_name
                ],
                "guide_topics": [
                    {"slug": g.slug, "title": g.title, "summary": g.summary}
                    for g in all_guides
                    if g.owner == ext_name
                ],
            }
        )
    failures = [
        {"name": f.name, "stage": f.stage, "reason": f.reason} for f in conn.failures()
    ]
    return {
        "ok": not failures,
        "group": EXTENSION_ENTRY_POINT_GROUP,
        "available": [{"name": ep.name, "value": ep.value} for ep in available],
        "loaded": loaded_items,
        "failures": failures,
    }


def cmd_ext_list(project: Project, args: argparse.Namespace) -> int:
    available = discover_extension_entry_points(project_root=project.project_root)
    payload = ext_list_to_dict(project, available)
    lines: list[str] = []
    if available:
        lines.append(f"Available extensions ({EXTENSION_ENTRY_POINT_GROUP}):")
        for ep in available:
            lines.append(f"- {ep.name} ({ep.value})")
    else:
        lines.append(f"No extensions installed in group `{EXTENSION_ENTRY_POINT_GROUP}`.")

    if payload["loaded"]:
        lines.append("Loaded extensions:")
        for item in payload["loaded"]:
            counts = (
                f"commands={len(item['commands'])}, checks={len(item['checks'])}, "
                f"setup_steps={len(item['setup_steps'])}, guides={len(item['guide_topics'])}"
            )
            lines.append(f"- {item['name']} ({counts})")
            for cmd in item["commands"]:
                lines.append(f"  command: {cmd['name']} - {cmd['summary']}")

    for failure in payload["failures"]:
        lines.append(f"[failed] {failure['name']} ({failure['stage']}): {failure['reason']}")

    emit_output(lines, payload, as_json=args.json)
    return EXIT_OK if payload["ok"] else EXIT_ERROR


def cmd_ext_run(project: Project, args: argparse.Namespace) -> int:
    cmd_name: str = args.cmd_name
    cmd_args: tuple[str, ...] = tuple(args.cmd_args)
    if cmd_name not in {spec.name for spec in project.connection.commands()}:
        raise Sk8rError(f"sk8r: there's no command `{cmd_name}`.", message_id="core.15d")

    action_payload: dict[str, Any] = {
        "action": "ext.run",
        "command": cmd_name,
        "args": cmd_args,
        "project_root": str(project.project_root),
    }
    enforce_before_action(project, f"command `{cmd_name}`", action_payload)

    trusted_paths = trusted_search_paths(project.project_root)

    def _exec_and_serialize() -> Any:
        result = project.connection.run_command(cmd_name, cmd_args)
        coerced = _to_json_value(result)
        json.dumps(coerced, ensure_ascii=True, allow_nan=False)
        return coerced

    json_result = run_contained(
        _exec_and_serialize,
        trusted_paths,
        f"extension command `{cmd_name}`",
        json_mode=bool(args.json),
    )

    after_failures = dispatch_after_action(project, action_payload)
    lines = [] if args.json else _format_command_result_lines(cmd_name, json_result)
    for failure in after_failures:
        lines.append(f"[warn] {failure.name} ({failure.stage}): {failure.reason}")
    payload: dict[str, Any] = {
        "ok": True,
        "command": cmd_name,
        "args": list(cmd_args),
        "result": json_result,
        "extension_failures": [
            {"name": f.name, "stage": f.stage, "reason": f.reason} for f in after_failures
        ],
    }
    emit_output(lines, payload, as_json=args.json)
    return EXIT_OK
