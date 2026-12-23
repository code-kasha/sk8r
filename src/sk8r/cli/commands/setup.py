"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse
from typing import Any

from sk8r.cli.extensions.loader import dispatch_after_action, enforce_before_action
from sk8r.cli.format import emit_output, setup_plan_to_dict, setup_result_to_dict
from sk8r.cli.models import EXIT_ERROR, EXIT_OK, CliUsageError
from sk8r.core.errors import SetupDriftError
from sk8r.core.paths import resolve_state_dir
from sk8r.core.project import Project
from sk8r.core.records.models import sanitize_display_text
from sk8r.core.setup import SharedFile, has_saved_local_setup


def follows_local_setup(args: argparse.Namespace) -> bool:
    if args.local:
        return True
    project_root = args.project.resolve(strict=False)
    state_dir = resolve_state_dir(project_root, state_dir=args.state_dir, local_mode=False)
    return has_saved_local_setup(project_root, state_dir)


def resolve_setup_mode(args: argparse.Namespace) -> str:
    requested_mode = getattr(args, "mode", None)
    if args.local and requested_mode == "project":
        raise CliUsageError("Cannot combine --local with --mode project.")
    if requested_mode is not None:
        return str(requested_mode)
    if follows_local_setup(args):
        return "local"
    if (args.project / "sk8r.toml").is_file():
        return "project"
    raise CliUsageError(
        "Choose whether to track sk8r.toml in the repo (--mode project) "
        "or keep it local-only (--mode local / --local)."
    )


def _shared_file_to_dict(item: SharedFile) -> dict[str, Any]:
    return {"path": item.relative_path, "state": item.state, "content": item.text}


def _shared_file_lines(files: tuple[SharedFile, ...]) -> list[str]:
    if not files:
        return ["Project files this setup would share: none."]
    lines = ["Project files this setup would share once committed. Read them before you commit:"]
    for item in files:
        text = item.text
        if text is None:
            reason = "contents not shown; open the file to review it"
            lines.append(f"[shared] {item.relative_path} ({item.state}; {reason})")
            continue
        lines.append(f"[shared] {item.relative_path} ({item.state}):")
        content_lines = text.splitlines()
        lines.extend(f"  | {line}" for line in content_lines)
        if any(sanitize_display_text(line) != line.replace("\t", " ") for line in content_lines):
            lines.append("  This file has hidden characters that aren't shown here. Use --json to see them.")
    return lines


def cmd_setup_plan(project: Project, args: argparse.Namespace) -> int:
    plan = project.setup.plan_setup(
        mode=resolve_setup_mode(args),
        guard_choice=args.guard,
        project_name=args.name,
        project_kind=args.kind,
    )
    shared = plan.shared_files()
    payload = setup_plan_to_dict(plan)
    payload["shared_files"] = [_shared_file_to_dict(item) for item in shared]
    emit_output([*plan.preview_lines(), *_shared_file_lines(shared)], payload, as_json=args.json)
    return EXIT_OK


def cmd_setup_check(project: Project, args: argparse.Namespace) -> int:
    plan = project.setup.plan_setup(
        mode=resolve_setup_mode(args),
        guard_choice=args.guard,
        project_name=args.name,
        project_kind=args.kind,
    )
    if plan.is_empty and not plan.failures:
        lines: list[str] = ["Setup check: up to date."]
        exit_code = EXIT_OK
    else:
        lines = list(plan.preview_lines())
        exit_code = EXIT_ERROR
    payload = setup_plan_to_dict(plan)
    payload["up_to_date"] = exit_code == EXIT_OK
    emit_output(lines, payload, as_json=args.json)
    return exit_code


def cmd_setup_apply(project: Project, args: argparse.Namespace) -> int:
    plan = project.setup.plan_setup(
        mode=resolve_setup_mode(args),
        guard_choice=args.guard,
        project_name=args.name,
        project_kind=args.kind,
    )
    if args.expect_digest is not None and plan.plan_digest != args.expect_digest:
        raise SetupDriftError(
            "sk8r: setup plan changed since preview. Run `sk8r setup plan` again to review.",
            message_id="core.22a",
        )
    action_payload = {
        "action": "setup.apply",
        "project_root": str(project.project_root),
        "plan_digest": plan.plan_digest,
        "action_count": len(plan.actions),
    }
    if args.yes and not args.dry_run and not plan.is_empty:
        enforce_before_action(project, "setup apply", action_payload)
    result = project.setup.apply_setup(
        plan,
        confirmed=args.yes,
        dry_run=args.dry_run,
        allow_external=args.allow_external,
    )
    after_failures = (
        dispatch_after_action(project, action_payload)
        if not args.dry_run and not result.cancelled and result.applied
        else ()
    )
    lines = [*plan.preview_lines(), result.message]
    for failure in after_failures:
        lines.append(f"[warn] {failure.name} ({failure.stage}): {failure.reason}")
    payload = setup_result_to_dict(result, plan)
    if after_failures:
        payload["extension_failures"] = [
            {"name": f.name, "stage": f.stage, "reason": f.reason} for f in after_failures
        ]
    emit_output(lines, payload, as_json=args.json)
    return EXIT_ERROR if plan.failures else EXIT_OK
