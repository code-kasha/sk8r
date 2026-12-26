"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from sk8r.cli.commands import (
    cmd_commit,
    cmd_context,
    cmd_docs_list,
    cmd_docs_read,
    cmd_doctor,
    cmd_guard_check,
    cmd_handoff_close,
    cmd_handoff_latest,
    cmd_handoff_list,
    cmd_handoff_read,
    cmd_handoff_write,
    cmd_log_append,
    cmd_log_read,
    cmd_mcp_serve,
    cmd_pulse_read,
    cmd_pulse_set,
    cmd_setup_apply,
    cmd_setup_check,
    cmd_setup_plan,
    cmd_status,
    cmd_undo_list,
    cmd_undo_preview,
    cmd_undo_resolve,
    cmd_undo_restore,
    cmd_workspace_status,
    follows_local_setup,
    resolve_setup_mode,
)
from sk8r.cli.extensions import cmd_ext_list, cmd_ext_run, load_requested_extensions
from sk8r.cli.format import emit_error
from sk8r.cli.models import EXIT_ERROR, EXIT_USAGE, CliUsageError
from sk8r.cli.parser import build_parser
from sk8r.core.errors import ConfirmationRequiredError, Sk8rError
from sk8r.core.project import Project

_LOCAL_SETUP_COMMANDS = frozenset({"context", "handoff", "log", "pulse"})


def _uses_local_mode(args: argparse.Namespace) -> bool:
    if args.command == "setup":
        return resolve_setup_mode(args) == "local"
    if args.command in _LOCAL_SETUP_COMMANDS:
        return follows_local_setup(args)
    return bool(args.local)


def build_project(args: argparse.Namespace) -> Project:
    if not args.project.is_dir():
        raise CliUsageError(f"Project path is not an existing directory: {args.project}")
    project = Project(
        args.project,
        state_dir=args.state_dir,
        local_mode=_uses_local_mode(args),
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
    if args.command == "status" and args.workspace is not None:
        if args.ext:
            raise CliUsageError("Cannot use --ext with read-only `status --workspace`.")
        return cmd_workspace_status(args)
    if args.command == "mcp":
        if args.ext:
            raise CliUsageError("Cannot use --ext with read-only `mcp` commands.")
        return cmd_mcp_serve(args)

    project = build_project(args)
    if args.command == "setup":
        if args.setup_action == "plan":
            return cmd_setup_plan(project, args)
        if args.setup_action == "check":
            return cmd_setup_check(project, args)
        return cmd_setup_apply(project, args)
    if args.command == "context":
        return cmd_context(project, args)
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
    if args.command == "handoff":
        if args.handoff_action == "write":
            return cmd_handoff_write(project, args)
        if args.handoff_action == "latest":
            return cmd_handoff_latest(project, args)
        if args.handoff_action == "list":
            return cmd_handoff_list(project, args)
        if args.handoff_action == "read":
            return cmd_handoff_read(project, args)
        return cmd_handoff_close(project, args)
    if args.command == "undo":
        if args.undo_action == "list":
            return cmd_undo_list(project, args)
        if args.undo_action == "preview":
            return cmd_undo_preview(project, args)
        if args.undo_action == "resolve":
            return cmd_undo_resolve(project, args)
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
