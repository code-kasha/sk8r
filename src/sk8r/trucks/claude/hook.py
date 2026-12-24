"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Gemini Helium (High)
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/claude.md
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, BinaryIO, TextIO

from sk8r.core.errors import Sk8rError, UnsafePathError
from sk8r.core.records.models import sanitize_display_text
from sk8r.guard.baseline import format_leads
from sk8r.guard.commands import check_command
from sk8r.guard.policy.loader import is_active_member, load_agent_policy
from sk8r.guard.policy.paths import evaluate_target_path
from sk8r.guard.watch import check_rule_changes, check_session_rules, record_rule_state
from sk8r.trucks._guard_files import is_guard_file, is_same_file
from sk8r.trucks.agy.hook import handle_session_start as shared_session_start
from sk8r.trucks.claude.config import MANAGED_FILES
from sk8r.trucks.claude.targets import (
    find_session_root,
    resolve_write_target,
)

_PATH_KEYS = {"Write": "file_path", "Edit": "file_path", "NotebookEdit": "notebook_path"}
_SHELL_TOOLS = frozenset({"Bash", "PowerShell"})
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


def _session_root(payload: dict[str, Any]) -> Path | None:
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR", "")
    session_dir = project_dir if project_dir.strip() else payload.get("cwd")
    return find_session_root(session_dir) if isinstance(session_dir, str) else None


def _handle_shell_pre_tool_use(payload: dict[str, Any], tool_name: str) -> dict[str, Any]:
    tool_input = payload.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str):
        return _deny("could not read the shell command.")
    raw_cwd = payload.get("cwd")
    if isinstance(raw_cwd, str) and raw_cwd.strip():
        cwd = Path(raw_cwd)
    else:
        project_dir = os.environ.get("CLAUDE_PROJECT_DIR", "")
        cwd = Path(project_dir) if project_dir.strip() else Path.cwd()
    try:
        root = _session_root(payload)
    except (UnsafePathError, OSError):
        root = None
    decision = check_command(
        command,
        shell=tool_name.lower(),
        cwd=cwd,
        project_root=root,
        protected_files=MANAGED_FILES,
    )
    if not decision.allowed:
        return _deny(decision.reason, decision.next_step)
    return {}


def handle_pre_tool_use(payload: dict[str, Any]) -> dict[str, Any]:
    tool_name = payload.get("tool_name")
    if isinstance(tool_name, str) and tool_name in _SHELL_TOOLS:
        return _handle_shell_pre_tool_use(payload, tool_name)
    path_key = _PATH_KEYS.get(tool_name) if isinstance(tool_name, str) else None
    tool_input = payload.get("tool_input")
    raw_path = tool_input.get(path_key) if path_key and isinstance(tool_input, dict) else None
    if not isinstance(raw_path, str):
        return _deny("could not identify the target file of this write.")

    try:
        session_root = _session_root(payload)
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
    if is_guard_file(target.root, target.relative_path):
        return _deny(
            f"{target.relative_path} can switch off the sk8r guard, so agents cannot edit it.",
            "Show the user the change and ask them to make it.",
        )
    return {}


def handle_post_tool_use(payload: dict[str, Any]) -> tuple[int, str]:
    tool_name = payload.get("tool_name")
    if not isinstance(tool_name, str) or tool_name not in _SHELL_TOOLS:
        return 0, ""
    try:
        root = _session_root(payload)
    except (UnsafePathError, OSError):
        return 0, ""
    if root is None or not (os.path.lexists(root / "sk8r.toml") or os.path.lexists(root / ".git")):
        return 0, ""
    changed = check_rule_changes(root, MANAGED_FILES)
    if not changed:
        return 0, ""
    names = ", ".join(changed)
    message = (
        f"sk8r: project rule files changed after the last command ({names}). "
        "Tell the user so they can verify whether they made the change.\n"
    )
    return 2, message


def handle_session_start(payload: dict[str, Any]) -> dict[str, Any]:
    parts: list[str] = []
    result = shared_session_start({"cwd": payload.get("cwd")})
    if result:
        summary = result["injectSteps"][0]["systemMessage"]["systemMessage"]
        parts.append(f"Project notes recorded by sk8r, for reference:\n{summary}")
    try:
        root = _session_root(payload)
        if root is not None and (os.path.lexists(root / "sk8r.toml") or os.path.lexists(root / ".git")):
            record_rule_state(root, MANAGED_FILES)
            drifted = check_session_rules(root)
            if drifted:
                names = ", ".join(drifted)
                parts.append(
                    f"sk8r notice: {names} currently differ from the committed version in Git. "
                    "Tell the user so they can review or commit the change."
                )
    except (Sk8rError, OSError, ValueError):
        return (
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": "\n\n".join(parts),
                }
            }
            if parts
            else {}
        )
    if not parts:
        return {}
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": "\n\n".join(parts),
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
        elif event in ("PostToolUse", "PostToolUseFailure"):
            code, message = handle_post_tool_use(payload)
            if code != 0:
                errors.write(message)
                return code
            response = {}
        elif event == "SessionStart":
            response = handle_session_start(payload)
        else:
            raise Sk8rError(f"unexpected hook event {event!r}")
    except Exception as exc:
        if event in ("SessionStart", "PostToolUse", "PostToolUseFailure"):
            return 0
        errors.write(
            f"sk8r: the guard check failed, so this action is blocked ({type(exc).__name__}: {exc}).\n"
        )
        return 2
    output.write(json.dumps(response, ensure_ascii=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
