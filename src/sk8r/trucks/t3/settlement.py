"""
Written by: GPT-6.3 Astra
Reviewed by: Gemini 4 Neon, Gemini Helium, Claude Opus 5.6, Gemini 4 Neon, Claude Opus 5.6, Gemini 4 Neon, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-28
Docs: src/sk8r/docs/code/trucks/t3.md
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from sk8r.core.git import RepoInfo
from sk8r.core.paths import assert_no_links_within, resolve_project_path
from sk8r.core.project import Project
from sk8r.crewmate.store import worktree_owner


def _check_thread(expected: str | None) -> None:
    active = os.environ.get("T3CODE_THREAD_ID")
    if (
        not isinstance(expected, str)
        or not expected
        or "\x00" in expected
        or any(c.isspace() for c in expected)
        or (active and active != expected)
    ):
        raise ValueError("Verify the current T3 thread before wrap-up.")


def _handoff_project(source: Project, info: RepoInfo) -> Project:
    if not info.is_worktree:
        return source
    owner = worktree_owner(info)
    if owner is None:
        raise ValueError("No durable main checkout found. Keep this worktree and thread open.")
    destination = owner / source.project_root.relative_to(info.root)
    assert_no_links_within(owner, destination)
    if not destination.is_dir() or destination.is_relative_to(info.root):
        raise ValueError("The matching main project is unavailable. Keep this worktree open.")
    main = Project.open(destination)
    registered = main.git().info
    if registered.root != owner or registered.git_dir != info.common_dir or registered.is_worktree:
        raise ValueError("Cannot verify the main checkout for this handoff.")
    settings = source.load_settings()
    target = main.load_settings()
    if source.local_mode != main.local_mode or any(
        settings.get("project", field) != target.get("project", field)
        for field in ("handoffs", "share_handoffs")
    ):
        raise ValueError("Handoff storage differs between checkouts. Keep this worktree open.")
    folder = resolve_project_path(
        main.state_dir if main.local_mode else destination, str(target.get("project", "handoffs"))
    )
    if folder.is_relative_to(info.root):
        raise ValueError("The handoff folder is inside the temporary worktree.")
    return main


def prepare_wrap_up(
    root: Path, *, request: str, handoff: dict[str, Any], expected_thread_id: str | None = None
) -> dict:
    from sk8r.handoff import open_handoff_service
    from sk8r.trucks.shared.session_summary import wrap_up_config

    _check_thread(expected_thread_id)
    rule = wrap_up_config(root)
    if not rule or " ".join(request.casefold().split()) != rule["trigger"]:
        raise ValueError("No matching direct wrap-up request.")
    if not isinstance(handoff, dict) or set(handoff) - {
        "from_actor",
        "summary",
        "next_steps",
        "refs",
        "notes",
    }:
        raise ValueError("Invalid handoff fields.")
    steps = handoff.get("next_steps")
    if (
        not isinstance(steps, list)
        or not steps
        or not all(isinstance(step, str) and step.strip() for step in steps)
    ):
        raise ValueError("Wrap-up requires a next step.")
    if not isinstance(handoff.get("refs", []), list):
        raise TypeError("Expected a list of references.")
    project = Project.open(root)
    git = project.git()
    destination = _handoff_project(project, git.info)
    service = open_handoff_service(destination)
    saved = service.create(**handoff, branch=git.current_branch(), head_commit=git.head_commit())
    try:
        if service.read(saved.handoff_id) != saved:
            raise ValueError("Handoff changed.")
    except Exception as error:
        raise ValueError(f"Could not verify handoff {saved.handoff_id}.") from error
    return {
        "handoff_id": saved.handoff_id,
        "handoff_project": str(destination.project_root),
        "expected_thread_id": expected_thread_id,
        "status": "settlement_pending",
        "arguments": {"action": rule["t3"]},
    }


def settlement_status(result: dict, *, expected_thread_id: str | None = None) -> str:
    _check_thread(expected_thread_id)
    if not isinstance(result, dict) or result.get("isError", False) is not False:
        raise ValueError("T3 settlement failed.")
    receipt = result.get("structuredContent", result)
    if "content" in result and "structuredContent" not in result:
        parts = result["content"]
        if (
            not isinstance(parts, list)
            or len(parts) != 1
            or not isinstance(parts[0], dict)
            or parts[0].get("type") != "text"
            or not isinstance(parts[0].get("text"), str)
        ):
            raise ValueError("Missing T3 settlement receipt.")
        receipt = json.loads(parts[0]["text"])
    if (
        not isinstance(receipt, dict)
        or receipt.get("isError", False) is not False
        or receipt.get("settlesWhenTurnEnds") is not True
    ):
        raise ValueError("T3 did not confirm settlement. Wrap-up is incomplete.")
    ids = [source["threadId"] for source in (result, receipt) if "threadId" in source]
    if any(identifier != expected_thread_id for identifier in ids):
        raise ValueError("Cannot verify settlement for the current thread.")
    if not ids:
        return "settlement_scheduled_unverified"
    return "settlement_scheduled"
