"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Claude Opus 5.5, Gemini Carbon (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/trucks/agy.md
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, TextIO

from sk8r.core.errors import Sk8rError, UnsafePathError
from sk8r.core.paths import resolve_project_path
from sk8r.core.project import Project
from sk8r.core.records.models import sanitize_display_text
from sk8r.core.records.pulse_format import parse_pulse_block
from sk8r.guard import GuardDecision, check_guard
from sk8r.handoff import open_handoff_service
from sk8r.trucks.agy.assets import PLUGIN_REL_DIR
from sk8r.trucks.agy.hook_paths import (
    collect_raw_root_aliases,
    extract_target_path,
    resolve_hook_project_root,
)

_MAX_PLAN_BYTES = 262144
_MAX_PULSE_LINE_CHARS = 160


def _is_plugin_self_path(rel_path: str) -> bool:
    norm = rel_path.lower() if os.name == "nt" else rel_path
    prefix = PLUGIN_REL_DIR.lower() if os.name == "nt" else PLUGIN_REL_DIR
    return norm == prefix or norm.startswith(f"{prefix}/")


def _format_guard_reason(decision: GuardDecision) -> str:
    parts = [decision.reason]
    if decision.next_step:
        parts.append(decision.next_step)
    return " ".join(part.strip() for part in parts if part and part.strip())


def handle_pre_tool_use(payload: dict[str, Any]) -> dict[str, Any]:
    project_root = resolve_hook_project_root(payload)
    if project_root is None:
        return {
            "decision": "deny",
            "reason": "sk8r could not resolve a workspace directory from the hook payload.",
        }

    raw_model = payload.get("modelName")
    if not isinstance(raw_model, str) or not raw_model.strip():
        return {
            "decision": "deny",
            "reason": "sk8r: missing, null, or non-string modelName in hook payload.",
        }
    model_name = raw_model.strip()
    is_auto = model_name.lower() == "auto"

    cwd_val = payload.get("cwd")
    cwd_path = Path(cwd_val) if isinstance(cwd_val, str) and cwd_val.strip() and Path(cwd_val).is_dir() else None

    tool_call = payload.get("toolCall")
    tool_args = tool_call.get("args") if isinstance(tool_call, dict) else None
    if not isinstance(tool_args, dict):
        return {
            "decision": "deny",
            "reason": "sk8r: write tool call is missing structured arguments; refusing unverified write.",
        }

    raw_roots = collect_raw_root_aliases(payload, project_root)
    try:
        target_path = extract_target_path(tool_args, project_root, cwd=cwd_path, raw_roots=raw_roots)
    except UnsafePathError as exc:
        return {"decision": "deny", "reason": f"sk8r: unsafe write target: {exc}"}

    if target_path is None:
        base_check = check_guard(project_root, model=None if is_auto else model_name, target_path=None)
        if not base_check.allowed:
            return {"decision": "deny", "reason": _format_guard_reason(base_check)}
        return {
            "decision": "deny",
            "reason": "sk8r: could not identify an unambiguous target file path for this write tool call.",
        }

    if _is_plugin_self_path(target_path):
        return {
            "decision": "deny",
            "reason": (
                f"sk8r: writes inside `{PLUGIN_REL_DIR}` are blocked to prevent disabling "
                "the Antigravity sk8r guard."
            ),
        }

    if is_auto:
        path_decision = check_guard(project_root, model=None, target_path=target_path)
        if not path_decision.allowed:
            return {"decision": "deny", "reason": _format_guard_reason(path_decision)}
        return {
            "decision": "ask",
            "reason": (
                "sk8r: Antigravity is using modelName='auto'. Confirm this write or switch "
                "to a named model listed under [teammates] in sk8r.toml."
            ),
        }

    decision = check_guard(project_root, model=model_name, target_path=target_path)
    if decision.allowed:
        return {"decision": "allow"}
    return {"decision": "deny", "reason": _format_guard_reason(decision)}


def _read_pulse_summary(project: Project) -> tuple[tuple[str, ...], str | None]:
    loaded = project.load_settings()
    plan_rel = str(loaded.get("project", "plan"))
    base = project.state_dir if project.local_mode else project.project_root
    plan_file = resolve_project_path(
        base, plan_rel, allow_git_dir=project.local_mode, check_target_symlink=True
    )
    if not plan_file.is_file():
        return (), None
    with plan_file.open("rb") as handle:
        raw = handle.read(_MAX_PLAN_BYTES + 1)
    if len(raw) > _MAX_PLAN_BYTES:
        return (), None
    found, in_progress, next_step, _ = parse_pulse_block(raw.decode("utf-8", errors="replace"))
    if not found:
        return (), None
    return in_progress, next_step


def _clip_line(text: str) -> str:
    clean = sanitize_display_text(text)
    if len(clean) <= _MAX_PULSE_LINE_CHARS:
        return clean
    return clean[: _MAX_PULSE_LINE_CHARS - 3].rstrip() + "..."


def handle_session_start(payload: dict[str, Any]) -> dict[str, Any]:
    project_root = resolve_hook_project_root(payload)
    if project_root is None:
        return {}
    if not (project_root / "sk8r.toml").is_file() and not (project_root / ".sk8r").is_dir():
        return {}

    lines: list[str] = []
    try:
        project = Project(project_root)
    except (Sk8rError, OSError, ValueError):
        return {}

    try:
        in_progress, next_step = _read_pulse_summary(project)
        if in_progress:
            safe_items = ", ".join(_clip_line(item) for item in in_progress[:3])
            lines.append(_clip_line(f"sk8r Pulse (in progress): {safe_items}"))
        if next_step:
            lines.append(_clip_line(f"sk8r Pulse (next): {next_step}"))
    except (Sk8rError, OSError, ValueError):
        pass

    try:
        open_count = open_handoff_service(project).count_open()
        if open_count > 0:
            noun = "handoff" if open_count == 1 else "handoffs"
            lines.append(f"sk8r: {open_count} open {noun} available (`sk8r handoff list`).")
    except (Sk8rError, OSError, ValueError):
        pass

    if not lines:
        return {}
    return {"injectSteps": [{"systemMessage": {"systemMessage": "\n".join(lines)}}]}


def dispatch_hook_payload(payload: dict[str, Any]) -> dict[str, Any]:
    event_name = payload.get("hookEventName")
    if event_name == "PreToolUse":
        return handle_pre_tool_use(payload)
    if event_name == "SessionStart":
        return handle_session_start(payload)
    return {}


def main(
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    argv: list[str] | None = None,
) -> int:
    in_stream = sys.stdin if stdin is None else stdin
    out_stream = sys.stdout if stdout is None else stdout
    cli_args = sys.argv[1:] if argv is None else argv
    if "--check" in cli_args:
        out_stream.write("ok\n")
        out_stream.flush()
        return 0
    response: dict[str, Any]
    event_name: object = None
    try:
        raw = in_stream.read()
        parsed = json.loads(raw) if raw.strip() else None
        if not isinstance(parsed, dict):
            response = {"decision": "deny", "reason": "sk8r: malformed or empty hook payload on stdin."}
        else:
            event_name = parsed.get("hookEventName")
            response = dispatch_hook_payload(parsed)
    except Exception as exc:
        if event_name == "SessionStart":
            response = {}
        else:
            response = {"decision": "deny", "reason": f"sk8r: hook failed safely ({type(exc).__name__}): {exc}"}
    out_stream.write(json.dumps(response, ensure_ascii=True) + "\n")
    out_stream.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
