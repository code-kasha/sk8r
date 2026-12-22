"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Gemini 4 Helium, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse

from sk8r.cli.format import emit_output, setup_plan_to_dict, setup_result_to_dict
from sk8r.cli.models import EXIT_ERROR, EXIT_OK, CliUsageError
from sk8r.core.errors import SetupDriftError
from sk8r.core.project import Project


def resolve_setup_mode(args: argparse.Namespace) -> str:
    requested_mode = getattr(args, "mode", None)
    if args.local and requested_mode == "project":
        raise CliUsageError("Cannot combine --local with --mode project.")
    if requested_mode is not None:
        return str(requested_mode)
    return "local" if args.local else "project"


def cmd_setup_plan(project: Project, args: argparse.Namespace) -> int:
    plan = project.setup.plan_setup(
        mode=resolve_setup_mode(args),
        guard_choice=args.guard,
        project_name=args.name,
        project_kind=args.kind,
    )
    emit_output(plan.preview_lines(), setup_plan_to_dict(plan), as_json=args.json)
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
    result = project.setup.apply_setup(
        plan,
        confirmed=args.yes,
        dry_run=args.dry_run,
        allow_external=args.allow_external,
    )
    lines = [*plan.preview_lines(), result.message]
    emit_output(lines, setup_result_to_dict(result, plan), as_json=args.json)
    return EXIT_ERROR if plan.failures else EXIT_OK
