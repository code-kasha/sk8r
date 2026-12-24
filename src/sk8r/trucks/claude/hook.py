"""
Written by: Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Gemini Helium (High)
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/claude.md
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, BinaryIO, TextIO

from sk8r.core.errors import Sk8rError, UnsafePathError
from sk8r.core.records.models import sanitize_display_text
from sk8r.guard.baseline import format_leads
from sk8r.guard.policy.loader import is_active_member, load_agent_policy
from sk8r.guard.policy.paths import evaluate_target_path
from sk8r.trucks.agy.hook import handle_session_start as shared_session_start
from sk8r.trucks.claude.config import LOCAL_SETTINGS_PATH, MANAGED_FILES, SETTINGS_PATH, SKILL_DIR
from sk8r.trucks.claude.targets import (
    WriteTarget,
    find_session_root,
    is_same_file,
    resolve_write_target,
)

_PATH_KEYS = {"Write": "file_path", "Edit": "file_path", "NotebookEdit": "notebook_path"}
_SHELL_TOOLS = ("Bash", "PowerShell")
_AFTER_TOOL_EVENTS = ("PostToolUse", "PostToolUseFailure")
_LONG_CONTEXT_SUFFIX = "[1m]"
_MAX_REASON_CHARS = 600


def _deny(*parts: str | None) -> dict[str, Any]:
    reason = " ".join(part.strip() for part in parts if part and part.strip())
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"sk8r: {sanitize_display_text(reason)[:_MAX_REASON_CHARS]}",
        }
    }


def _is_managed_config(target: WriteTarget) -> bool:
    key = target.relative_path.casefold()
    skill_dir = SKILL_DIR.casefold()
    return (
        key in (SETTINGS_PATH, LOCAL_SETTINGS_PATH, skill_dir)
        or key.startswith(f"{skill_dir}/")
        or any(is_same_file(target.path, target.root, name) for name in MANAGED_FILES)
    )


def handle_pre_tool_use(payload: dict[str, Any]) -> dict[str, Any]:
    tool_name = payload.get("tool_name")
    if tool_name in _SHELL_TOOLS:
        return {}
    path_key = _PATH_KEYS.get(tool_name) if isinstance(tool_name, str) else None
    tool_input = payload.get("tool_input")
    raw_path = tool_input.get(path_key) if path_key and isinstance(tool_input, dict) else None
    if not isinstance(raw_path, str):
        return _deny("could not identify the target file of this write.")

    try:
        project_dir = os.environ.get("CLAUDE_PROJECT_DIR", "")
        session_dir = project_dir if project_dir.strip() else payload.get("cwd")
        session_root = find_session_root(session_dir) if isinstance(session_dir, str) else None
        target = resolve_write_target(raw_path, session_root)
    except (UnsafePathError, OSError) as exc:
        return _deny("unsafe write target.", str(exc))
    if target is None:
        return {}

    policy, issue = load_agent_policy(target.root)
    if policy is None:
        assert issue is not None
        return _deny(issue.reason, issue.next_step)

    leads = format_leads(policy.leads)
    model = payload.get("model")
    if not isinstance(model, str) or not model.strip():
        return _deny(
            "Claude Code did not report the active model.",
            "Ask the user to update to Claude Code 2.1.345 or later.",
        )
    if not any(
        is_active_member(policy.teammates, name)
        for name in (model, model.removesuffix(_LONG_CONTEXT_SUFFIX))
    ):
        return _deny(
            f"{model} has no active agreement entry in sk8r.toml.",
            f"Stop writing. Send a read-only proposal or draft to {leads}.",
        )

    _, path_issue = evaluate_target_path(policy, target.relative_path)
    if path_issue is not None:
        return _deny(path_issue.reason, path_issue.next_step)
    for protected in ("sk8r.toml", policy.agreement):
        if is_same_file(target.path, target.root, protected):
            return _deny(f"{target.relative_path} is the owner-managed {protected}.")
    if _is_managed_config(target):
        return _deny(
            f"{target.relative_path} can switch off the sk8r guard, so agents cannot edit it.",
            "Show the user the change and ask them to make it.",
        )
    return {}


def handle_session_start(payload: dict[str, Any]) -> dict[str, Any]:
    result = shared_session_start({"cwd": payload.get("cwd")})
    if not result:
        return {}
    summary = result["injectSteps"][0]["systemMessage"]["systemMessage"]
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": f"Project notes recorded by sk8r, for reference:\n{summary}",
        }
    }


def main(
    stdin: BinaryIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    argv: list[str] | None = None,
) -> int:
    output = sys.stdout if stdout is None else stdout
    errors = sys.stderr if stderr is None else stderr
    if "--check" in (sys.argv[1:] if argv is None else argv):
        output.write("ok\n")
        return 0
    event: object = None
    try:
        payload = json.loads((sys.stdin.buffer if stdin is None else stdin).read())
        event = payload.get("hook_event_name")
        if event == "PreToolUse":
            response = handle_pre_tool_use(payload)
        elif event == "SessionStart":
            response = handle_session_start(payload)
        elif event in _AFTER_TOOL_EVENTS:
            response = {}
        else:
            raise Sk8rError(f"unexpected hook event {event!r}")
    except Exception as exc:
        if event == "SessionStart":
            return 0
        errors.write(f"sk8r: the write check failed, so this write is blocked ({type(exc).__name__}: {exc}).\n")
        return 2
    output.write(json.dumps(response, ensure_ascii=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
