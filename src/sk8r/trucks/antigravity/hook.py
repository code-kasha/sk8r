"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Claude Opus 5.5, Gemini Carbon (High), Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/antigravity.md
"""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from sk8r.core.errors import UnsafePathError
from sk8r.core.records.models import sanitize_display_text
from sk8r.trucks.antigravity.payload import (
    extract_target_paths,
    find_hook_cwd,
    resolve_hook_project_root,
)
from sk8r.trucks.shared.session_summary import session_summary
from sk8r.trucks.shared.targets import resolve_write_target
from sk8r.trucks.shared.writes import ModelClaim, refuse_writes

_MAX_REASON_CHARS = 600
_MISSING_MODEL = (
    "missing, null, or non-string modelName in hook payload.",
    "Ask the user to update Antigravity or start a new session.",
)


def _deny(reason: str) -> dict[str, Any]:
    return {"decision": "deny", "reason": f"sk8r: {sanitize_display_text(reason)[:_MAX_REASON_CHARS]}"}


def handle_pre_tool_use(payload: dict[str, Any]) -> dict[str, Any]:
    project_root = resolve_hook_project_root(payload)
    if project_root is None:
        return _deny("could not resolve a workspace directory from the hook payload.")
    raw_model = payload.get("modelName")
    names = (raw_model.strip(),) if isinstance(raw_model, str) and raw_model.strip() else ()
    is_auto = bool(names) and names[0].lower() == "auto"

    tool_call = payload.get("toolCall")
    tool_args = tool_call.get("args") if isinstance(tool_call, dict) else None
    if not isinstance(tool_args, dict):
        return _deny("write tool call is missing structured arguments; refusing unverified write.")
    try:
        raw_paths = extract_target_paths(tool_args)
        cwd = find_hook_cwd(payload) or project_root
        targets = [
            target
            for raw in raw_paths
            if (target := resolve_write_target(raw, project_root, cwd, stay_inside=True)) is not None
        ]
    except (UnsafePathError, OSError) as exc:
        return _deny(f"unsafe write target: {exc}")
    if len({target.path for target in targets}) != 1:
        return _deny("could not identify an unambiguous target file path for this write tool call.")
    refusal = refuse_writes(targets, ModelClaim(names, _MISSING_MODEL, is_auto=is_auto))
    if refusal is not None:
        return _deny(refusal.text())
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
    raise ValueError(f"unexpected hook event {event_name!r}")


def main(
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    argv: list[str] | None = None,
) -> int:
    in_stream = sys.stdin.buffer if stdin is None else stdin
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
