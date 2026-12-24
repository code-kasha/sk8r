"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Claude Opus 5.5, Gemini Carbon (High), Gemini Helium (High)
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/agy.md
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, TextIO

from sk8r.core.errors import UnsafePathError
from sk8r.guard import GuardDecision, check_guard
from sk8r.trucks._guard_files import is_guard_file, is_same_file
from sk8r.trucks._session_context import session_summary
from sk8r.trucks.agy.assets import PLUGIN_REL_DIR
from sk8r.trucks.agy.hook_paths import (
    collect_raw_root_aliases,
    extract_target_path,
    resolve_hook_project_root,
)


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

    decision = check_guard(project_root, model=None if is_auto else model_name, target_path=target_path)
    if not decision.allowed:
        return {"decision": "deny", "reason": _format_guard_reason(decision)}
    for protected in filter(None, ("sk8r.toml", decision.agreement_path)):
        if is_same_file(project_root / target_path, project_root, protected):
            return {"decision": "deny", "reason": f"sk8r: {target_path} is the owner-managed {protected}."}
    if is_guard_file(project_root, target_path):
        return {
            "decision": "deny",
            "reason": f"sk8r: {target_path} can switch off a sk8r guard. Ask the user to make this change.",
        }
    if is_auto:
        return {
            "decision": "ask",
            "reason": (
                "sk8r: Antigravity is using modelName='auto'. Confirm this write or switch "
                "to a named model listed under [teammates] in sk8r.toml."
            ),
        }

    return {"decision": "allow"}


def handle_session_start(payload: dict[str, Any]) -> dict[str, Any]:
    project_root = resolve_hook_project_root(payload)
    summary = session_summary(project_root) if project_root is not None else ""
    if not summary:
        return {}
    return {"injectSteps": [{"systemMessage": {"systemMessage": summary}}]}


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
