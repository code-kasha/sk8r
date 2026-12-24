"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon
Reviewed by: Gemini Helium (Medium), GPT-6.3 Astra, Claude Opus 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, BinaryIO, TextIO

from sk8r.core.errors import Sk8rError, UnsafePathError
from sk8r.core.records.models import sanitize_display_text
from sk8r.guard.baseline import format_leads
from sk8r.guard.policy.loader import load_agent_policy
from sk8r.guard.policy.paths import evaluate_target_path
from sk8r.trucks._session_context import session_summary
from sk8r.trucks.opencode.config import (
    PROTECTED_FILES,
    WRITE_TOOLS,
)
from sk8r.trucks.opencode.targets import (
    WriteTarget,
    extract_patch_paths,
    find_session_root,
    is_same_file,
    resolve_write_target,
)

_MAX_INPUT = 1024 * 1024
_MAX_REASON_CHARS = 600
_PATH_KEYS = ("path", "filePath", "file_path")
_PATCH_KEYS = ("patchText", "patch", "command", "input")


def _allow() -> dict[str, Any]:
    return {"decision": "allow"}


def _deny(*parts: str | None) -> dict[str, Any]:
    reason = " ".join(part.strip() for part in parts if part and part.strip())
    clean = sanitize_display_text(reason)[:_MAX_REASON_CHARS] or "write denied."
    return {"decision": "deny", "reason": f"sk8r: {clean}"}


def _all_strs(data: Any, keys: tuple[str, ...]) -> tuple[str, ...]:
    if not isinstance(data, dict):
        return ()
    found: list[str] = []
    for key in keys:
        if key not in data or data[key] is None:
            continue
        value = data[key]
        if not isinstance(value, str) or not value.strip():
            raise UnsafePathError(f"Expected `{key}` to be a non-empty string.")
        found.append(value)
    return tuple(dict.fromkeys(found))


def _patch_texts(data: Any) -> tuple[str, ...]:
    if isinstance(data, str):
        return (data,) if data.strip() else ()
    return _all_strs(data, _PATCH_KEYS)


def _collect_paths(tool: str, tool_input: Any) -> tuple[str, ...]:
    if tool == "multiedit":
        top_paths = _all_strs(tool_input, _PATH_KEYS)
        paths: list[str] = list(top_paths)
        if isinstance(tool_input, dict) and "edits" in tool_input:
            edits = tool_input["edits"]
            if not isinstance(edits, list):
                raise UnsafePathError("Expected multiedit `edits` to be a list.")
            for item in edits:
                if not isinstance(item, dict):
                    raise UnsafePathError("Expected each multiedit entry to be an object.")
                item_paths = _all_strs(item, _PATH_KEYS)
                if item_paths:
                    paths.extend(item_paths)
                elif not top_paths:
                    raise UnsafePathError("A multiedit entry is missing a target file path.")
        return tuple(dict.fromkeys(paths))
    if tool in ("patch", "apply_patch"):
        texts = _patch_texts(tool_input)
        paths = [path for text in texts for path in extract_patch_paths(text)]
        return tuple(dict.fromkeys(paths))
    return _all_strs(tool_input, _PATH_KEYS)


def _model_candidates(model: Any) -> tuple[str, ...]:
    if isinstance(model, str):
        clean = model.strip()
        return (clean,) if clean else ()
    if isinstance(model, dict):
        provider = model.get("providerID") or model.get("provider")
        model_id = model.get("id") or model.get("modelID")
        found: list[str] = []
        if isinstance(provider, str) and provider.strip() and isinstance(model_id, str) and model_id.strip():
            found.append(f"{provider.strip()}/{model_id.strip()}")
        if isinstance(model_id, str) and model_id.strip():
            found.append(model_id.strip())
        return tuple(dict.fromkeys(found))
    return ()


def _is_active_model(teammates: dict[str, dict[str, Any]], candidates: tuple[str, ...]) -> bool:
    active_models = {
        model.strip()
        for member in teammates.values()
        if member.get("active", True)
        and isinstance((model := member.get("model")), str)
        and model.strip()
    }
    return any(name in active_models for name in candidates)


def _is_protected_config(target: WriteTarget) -> bool:
    parts = target.relative_path.casefold().split("/")
    if parts[-1] in ("opencode.json", "opencode.jsonc"):
        return True
    for index, part in enumerate(parts):
        if part != ".opencode":
            continue
        rest = parts[index + 1 :]
        if rest and rest[0] in ("plugin", "plugins"):
            return True
        if rest[:2] == ["skills", "sk8r"]:
            return True
    return any(is_same_file(target.path, target.root, name) for name in PROTECTED_FILES)


def handle_tool_execute_before(payload: dict[str, Any]) -> dict[str, Any]:
    raw_tool = payload.get("tool")
    tool = raw_tool.lower() if isinstance(raw_tool, str) else ""
    permission = payload.get("permission")
    if not tool or (tool not in WRITE_TOOLS and permission != "edit"):
        return _allow()

    try:
        raw_paths = _collect_paths(tool, payload.get("input"))
    except UnsafePathError as exc:
        return _deny("unsafe patch target.", str(exc))
    if not raw_paths:
        return _deny("could not identify the target file of this write.")

    try:
        raw_cwd = payload.get("cwd")
        cwd = Path(raw_cwd) if isinstance(raw_cwd, str) and raw_cwd.strip() else None
        raw_root = payload.get("worktree") or raw_cwd
        session_root = find_session_root(raw_root) if isinstance(raw_root, str) else None
        targets = [
            target
            for raw in raw_paths
            if (target := resolve_write_target(raw, session_root, cwd)) is not None
        ]
    except (UnsafePathError, OSError) as exc:
        return _deny("unsafe write target.", str(exc))
    if not targets:
        return _allow()

    candidates = _model_candidates(payload.get("model"))
    for target in targets:
        policy, issue = load_agent_policy(target.root)
        if policy is None:
            assert issue is not None
            return _deny(issue.reason, issue.next_step)
        leads = format_leads(policy.leads)
        if not candidates:
            return _deny(
                "OpenCode did not report the active model.",
                "Start a fresh session or confirm the sk8r OpenCode plugin is up to date.",
            )
        if not _is_active_model(policy.teammates, candidates):
            return _deny(
                f"{candidates[0]} has no active agreement entry in sk8r.toml.",
                f"Stop writing. Send a read-only proposal or draft to {leads}.",
            )
        _, path_issue = evaluate_target_path(policy, target.relative_path)
        if path_issue is not None:
            return _deny(path_issue.reason, path_issue.next_step)
        for protected in ("sk8r.toml", policy.agreement):
            if is_same_file(target.path, target.root, protected):
                return _deny(f"{target.relative_path} is the owner-managed {protected}.")
        if _is_protected_config(target):
            return _deny(
                f"{target.relative_path} can switch off the sk8r guard, so agents cannot edit it.",
                "Show the user the change and ask them to make it.",
            )
    return _allow()


def handle_session_context(payload: dict[str, Any]) -> dict[str, Any]:
    raw_cwd = payload.get("cwd")
    if not isinstance(raw_cwd, str) or not raw_cwd.strip():
        return {}
    try:
        root = find_session_root(raw_cwd)
        if root is None:
            return {}
        summary = session_summary(root)
    except (Sk8rError, OSError, ValueError):
        return {}
    if not summary:
        return {}
    return {
        "context": (
            "Project notes recorded by sk8r, for reference:\n"
            f"{summary}"
        )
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
        stream = sys.stdin.buffer if stdin is None else stdin
        raw = stream.read(_MAX_INPUT + 1)
        if len(raw) > _MAX_INPUT:
            raise ValueError("Hook payload exceeds the input limit.")
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise TypeError("Expected a JSON object.")
        event = payload.get("event")
        if event == "tool.execute.before":
            response = handle_tool_execute_before(payload)
        elif event == "session.context":
            response = handle_session_context(payload)
        else:
            raise Sk8rError(f"unexpected hook event {event!r}")
    except Exception as exc:
        if event == "session.context":
            output.write("{}\n")
            return 0
        errors.write(f"sk8r: the write check failed, so this write is blocked ({type(exc).__name__}: {exc}).\n")
        return 2
    output.write(json.dumps(response, ensure_ascii=True) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
