"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Gemini 4 Helium, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from sk8r import __version__


def _add_common_flags(parser: argparse.ArgumentParser, *, suppress_defaults: bool = False) -> None:
    if suppress_defaults:
        parser.add_argument(
            "--project", type=Path, default=argparse.SUPPRESS, help="Project root folder"
        )
        parser.add_argument(
            "--state-dir", type=Path, default=argparse.SUPPRESS, help="Explicit state folder"
        )
        parser.add_argument(
            "--local", action="store_true", default=argparse.SUPPRESS, help="Use local-only mode"
        )
        parser.add_argument(
            "--json", action="store_true", default=argparse.SUPPRESS, help="Emit JSON output"
        )
    else:
        parser.add_argument("--project", type=Path, default=Path("."), help="Project root folder")
        parser.add_argument("--state-dir", type=Path, default=None, help="Explicit state folder")
        parser.add_argument("--local", action="store_true", help="Use local-only mode")
        parser.add_argument("--json", action="store_true", help="Emit JSON output")


def _add_subparser(
    subparsers: Any,
    name: str,
    *,
    help_text: str | None = None,
) -> argparse.ArgumentParser:
    kwargs: dict[str, Any] = {"allow_abbrev": False}
    if help_text is not None:
        kwargs["help"] = help_text
    subparser: argparse.ArgumentParser = subparsers.add_parser(name, **kwargs)
    _add_common_flags(subparser, suppress_defaults=True)
    return subparser


def _add_setup_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--mode", choices=("project", "local"), default=None)
    parser.add_argument("--guard", choices=("strict", "soft", "off"), default="strict")
    parser.add_argument("--name", default=None)
    parser.add_argument("--kind", default=None)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sk8r",
        description="sk8r project continuity CLI",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"sk8r {__version__}")
    _add_common_flags(parser)

    sub = parser.add_subparsers(dest="command", required=True)

    setup_p = _add_subparser(sub, "setup", help_text="Plan, check, or apply project setup")
    setup_sub = setup_p.add_subparsers(dest="setup_action", required=True)
    for action in ("plan", "check"):
        action_p = _add_subparser(setup_sub, action)
        _add_setup_flags(action_p)
    apply_p = _add_subparser(setup_sub, "apply")
    _add_setup_flags(apply_p)
    apply_p.add_argument("--yes", action="store_true")
    apply_p.add_argument("--dry-run", action="store_true")
    apply_p.add_argument("--allow-external", action="store_true")
    apply_p.add_argument("--expect-digest", default=None)

    doctor_p = _add_subparser(sub, "doctor", help_text="Run read-only project health checks")
    doctor_p.add_argument("--quick", action="store_true")

    _add_subparser(sub, "status", help_text="Show Git worktree summary")

    docs_p = _add_subparser(sub, "docs", help_text="Browse packaged offline documentation")
    docs_sub = docs_p.add_subparsers(dest="docs_action", required=True)
    _add_subparser(docs_sub, "list")
    docs_read_p = _add_subparser(docs_sub, "read")
    docs_read_p.add_argument("topic")

    pulse_p = _add_subparser(sub, "pulse", help_text="Read or update the plan Pulse")
    pulse_sub = pulse_p.add_subparsers(dest="pulse_action", required=True)
    pulse_read_p = _add_subparser(pulse_sub, "read")
    pulse_read_p.add_argument("--chat-id", default="default")
    pulse_read_p.add_argument("--new-chat", action="store_true")
    pulse_set_p = _add_subparser(pulse_sub, "set")
    progress_group = pulse_set_p.add_mutually_exclusive_group()
    progress_group.add_argument("--in-progress", action="append", default=None)
    progress_group.add_argument("--clear-in-progress", action="store_true")
    next_group = pulse_set_p.add_mutually_exclusive_group()
    next_group.add_argument("--next", dest="next_step", default=None)
    next_group.add_argument("--clear-next", action="store_true")

    log_p = _add_subparser(sub, "log", help_text="Read or append project log entries")
    log_sub = log_p.add_subparsers(dest="log_action", required=True)
    log_read_p = _add_subparser(log_sub, "read")
    log_read_p.add_argument("--limit", type=int, default=20)
    log_append_p = _add_subparser(log_sub, "append")
    log_append_p.add_argument("message")
    log_append_p.add_argument("--actor", default="sk8r")

    undo_p = _add_subparser(sub, "undo", help_text="List, preview, or restore undo history")
    undo_sub = undo_p.add_subparsers(dest="undo_action", required=True)
    _add_subparser(undo_sub, "list")
    _add_subparser(undo_sub, "preview")
    undo_restore_p = _add_subparser(undo_sub, "restore")
    undo_restore_p.add_argument("--yes", action="store_true")
    undo_restore_p.add_argument("--dry-run", action="store_true")
    undo_restore_p.add_argument("--expect-digest", default=None)

    return parser
