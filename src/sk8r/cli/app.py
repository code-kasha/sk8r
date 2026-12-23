"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from sk8r.cli.ext_cmds import cmd_ext_list, cmd_ext_run
from sk8r.cli.ext_loader import load_requested_extensions
from sk8r.cli.format import emit_error
from sk8r.cli.git_cmds import cmd_commit
from sk8r.cli.guard_cmds import cmd_guard_check
from sk8r.cli.inspect_cmds import cmd_docs_list, cmd_docs_read, cmd_doctor, cmd_status
from sk8r.cli.models import EXIT_ERROR, EXIT_USAGE, CliUsageError
from sk8r.cli.parser import build_parser
from sk8r.cli.records_cmds import cmd_log_append, cmd_log_read, cmd_pulse_read, cmd_pulse_set
from sk8r.cli.setup_cmds import (
    cmd_setup_apply,
    cmd_setup_check,
    cmd_setup_plan,
    resolve_setup_mode,
)
from sk8r.cli.undo_cmds import cmd_undo_list, cmd_undo_preview, cmd_undo_restore
from sk8r.core.errors import ConfirmationRequiredError, Sk8rError
from sk8r.core.project import Project


def build_project(args: argparse.Namespace) -> Project:
    if not args.project.is_dir():
        raise CliUsageError(f"Project path is not an existing directory: {args.project}")
    local_mode = resolve_setup_mode(args) == "local" if args.command == "setup" else bool(args.local)
    project = Project(
        args.project,
        state_dir=args.state_dir,
        local_mode=local_mode,
    )
    strict_ext = not (args.command == "ext" and getattr(args, "ext_action", None) == "list")
    load_requested_extensions(
        project,
        args.ext or (),
        strict=strict_ext,
        json_mode=bool(args.json),
    )
    return project


def dispatch(args: argparse.Namespace) -> int:
    if args.command == "docs":
        if args.ext:
            raise CliUsageError("Cannot use --ext with offline `docs` commands.")
        if args.docs_action == "list":
            return cmd_docs_list(args)
        return cmd_docs_read(args)

    project = build_project(args)
    if args.command == "setup":
        if args.setup_action == "plan":
            return cmd_setup_plan(project, args)
        if args.setup_action == "check":
            return cmd_setup_check(project, args)
        return cmd_setup_apply(project, args)
    if args.command == "doctor":
        return cmd_doctor(project, args)
    if args.command == "guard":
        return cmd_guard_check(project, args)
    if args.command == "status":
        return cmd_status(project, args)
    if args.command == "commit":
        return cmd_commit(project, args)
    if args.command == "ext":
        if args.ext_action == "list":
            return cmd_ext_list(project, args)
        return cmd_ext_run(project, args)
    if args.command == "pulse":
        if args.pulse_action == "read":
            return cmd_pulse_read(project, args)
        return cmd_pulse_set(project, args)
    if args.command == "log":
        if args.log_action == "read":
            return cmd_log_read(project, args)
        return cmd_log_append(project, args)
    if args.command == "undo":
        if args.undo_action == "list":
            return cmd_undo_list(project, args)
        if args.undo_action == "preview":
            return cmd_undo_preview(project, args)
        return cmd_undo_restore(project, args)
    raise CliUsageError(f"Unknown command: {args.command}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        if exc.code is None:
            return 0
        return exc.code if isinstance(exc.code, int) else EXIT_ERROR
    try:
        return dispatch(args)
    except ConfirmationRequiredError as exc:
        emit_error(
            str(exc),
            code=type(exc).__name__,
            as_json=args.json,
            message_id=exc.message_id,
        )
        return EXIT_USAGE
    except Sk8rError as exc:
        emit_error(
            str(exc),
            code=type(exc).__name__,
            as_json=args.json,
            message_id=exc.message_id,
        )
        return EXIT_ERROR
    except CliUsageError as exc:
        emit_error(str(exc), code=type(exc).__name__, as_json=args.json)
        return EXIT_USAGE
    except OSError as exc:
        emit_error(str(exc), code=type(exc).__name__, as_json=args.json)
        return EXIT_ERROR
