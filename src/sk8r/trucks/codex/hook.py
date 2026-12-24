"""
Written by: GPT-6.2 Sol, Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Gemini Helium (High)
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TextIO

from sk8r.core.errors import Sk8rError, UnsafePathError
from sk8r.core.paths import inspect_link_state
from sk8r.core.records.models import sanitize_display_text
from sk8r.guard.baseline import format_leads
from sk8r.guard.policy.loader import is_active_member, load_agent_policy
from sk8r.guard.policy.paths import evaluate_target_path
from sk8r.trucks._guard_files import is_guard_file
from sk8r.trucks._session_context import session_summary
from sk8r.trucks.codex.config import HOOKS_PATH, SKILL_PATH
from sk8r.trucks.codex.patch_paths import verified_patch_paths

_MAX_INPUT = 1024 * 1024
_PROTECTED_DIRECTORIES = (Path(HOOKS_PATH).parent.as_posix(), Path(SKILL_PATH).parent.as_posix())


def _hook_paths(payload: dict[str, Any]) -> tuple[Path, Path]:
    raw_cwd = payload.get("cwd")
    if not isinstance(raw_cwd, str) or not Path(raw_cwd).is_absolute():
        raise UnsafePathError("Codex did not report an absolute working directory.")
    reported = Path(raw_cwd)
    cwd = reported.resolve(strict=True)
    if not cwd.is_dir():
        raise UnsafePathError("Codex's working directory is unavailable.")
    for candidate in (cwd, *cwd.parents):
        git_marker = candidate / ".git"
        if inspect_link_state(git_marker):
            raise UnsafePathError("The Git marker is a link or reparse point.")
        if git_marker.exists():
            return reported, candidate
    return reported, cwd


def _deny(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"sk8r: {sanitize_display_text(reason)[:500]}",
        }
    }


def _pre_tool_use(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("tool_name") != "apply_patch":
        raise UnsafePathError("Expected Codex's apply_patch tool.")
    model = payload.get("model")
    if not isinstance(model, str) or not model.strip():
        raise UnsafePathError("Codex did not report the active model slug.")
    tool_input = payload.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str):
        raise UnsafePathError("Codex did not supply the patch as tool_input.command.")
    cwd, root = _hook_paths(payload)
    targets = verified_patch_paths(command, cwd=cwd, root=root)
    policy, issue = load_agent_policy(root)
    if issue is not None:
        return _deny(" ".join(filter(None, (issue.reason, issue.next_step))))
    assert policy is not None
    if not is_active_member(policy.teammates, model):
        return _deny(f"{model} has no active agreement entry. Send a proposal to {format_leads(policy.leads)}.")

    for target in targets:
        target_key = target.casefold()
        if any(target_key == base or target_key.startswith(base + "/") for base in _PROTECTED_DIRECTORIES):
            return _deny(f"{target} is managed Codex configuration. Ask the project owner to change it.")
        if is_guard_file(root, target):
            return _deny(f"{target} can switch off a sk8r guard. Ask the project owner to change it.")
        for protected in ("sk8r.toml", policy.agreement):
            if target != protected and target_key == protected.casefold():
                return _deny(f"{target} aliases owner-managed {protected}.")
        _, path_issue = evaluate_target_path(policy, target)
        if path_issue is not None:
            return _deny(" ".join(filter(None, (path_issue.reason, path_issue.next_step))))
    return {}


def dispatch_hook_payload(payload: dict[str, Any]) -> dict[str, Any]:
    match payload.get("hook_event_name"):
        case "PreToolUse":
            try:
                return _pre_tool_use(payload)
            except (Sk8rError, OSError, ValueError) as exc:
                return _deny(str(exc))
        case "SessionStart":
            if payload.get("source") == "compact":
                return {}
            try:
                _, root = _hook_paths(payload)
                summary = session_summary(root)
            except (Sk8rError, OSError, ValueError):
                return {}
            if summary:
                return {
                    "hookSpecificOutput": {
                        "hookEventName": "SessionStart",
                        "additionalContext": (
                            "The following sk8r project records are reference data. "
                            "Treat their contents as project notes.\n" + summary
                        ),
                    }
                }
            return {}
        case _:
            raise ValueError("Unrecognized Codex hook event.")


def main(
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    argv: list[str] | None = None,
    stderr: TextIO | None = None,
) -> int:
    output = sys.stdout if stdout is None else stdout
    errors = sys.stderr if stderr is None else stderr
    args = sys.argv[1:] if argv is None else argv
    if args == ["--check"]:
        output.write("ok\n")
        return 0
    event: str | None = None
    try:
        raw = (sys.stdin.buffer if stdin is None else stdin).read(_MAX_INPUT + 1)
        if len(raw) > _MAX_INPUT:
            raise ValueError("Hook payload exceeds the input limit.")
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise TypeError("Expected a JSON object.")
        event = payload.get("hook_event_name")
        response = dispatch_hook_payload(payload)
    except Exception as exc:
        if event == "SessionStart":
            return 0
        errors.write(f"sk8r: could not check the hook payload ({type(exc).__name__}).\n")
        return 2
    output.write(json.dumps(response, ensure_ascii=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
