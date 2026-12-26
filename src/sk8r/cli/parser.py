"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from sk8r import __version__
from sk8r.context import DEFAULT_HANDOFF_LIMIT, DEFAULT_HEALTH_LIMIT, DEFAULT_LOG_LIMIT

_EXT_RUN_VALUE_FLAGS = frozenset({"--project", "--state-dir", "--ext"})


def _find_passthrough_sep(tokens: list[str]) -> tuple[int | None, bool]:
    has_positional = False
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            return i, has_positional
        if tok in _EXT_RUN_VALUE_FLAGS:
            i += 2
            continue
        if not tok.startswith("-"):
            has_positional = True
        i += 1
    return None, has_positional


class _ExtSubParser(argparse.ArgumentParser):
    def __init__(self, *args: Any, is_ext_run: bool = False, **kwargs: Any) -> None:
        self._is_ext_run = is_ext_run
        super().__init__(*args, **kwargs)

    def parse_known_args(
        self,
        *args: Any,
        **kwargs: Any,
    ) -> tuple[Any, list[str]]:
        if not self._is_ext_run:
            return super().parse_known_args(*args, **kwargs)
        raw_args = args[0] if args else kwargs.get("args")
        namespace = args[1] if len(args) > 1 else kwargs.get("namespace")
        raw = list(sys.argv[1:]) if raw_args is None else list(raw_args)
        sep, has_positional = _find_passthrough_sep(raw)
        extra_tail: list[str] = []
        if sep is not None:
            head = raw[:sep]
            tail = raw[sep + 1 :]
            if not has_positional and tail:
                parse_head = [*head, "--", tail[0]]
                extra_tail = tail[1:]
            else:
                parse_head = head
                extra_tail = tail
        else:
            parse_head = raw
        ns, extras = super().parse_known_args(parse_head, namespace)
        folded = list(getattr(ns, "cmd_args", []))
        remaining: list[str] = []
        for idx, tok in enumerate(extras):
            if tok.startswith("-"):
                remaining = extras[idx:]
                break
            folded.append(tok)
        folded.extend(extra_tail)
        ns.cmd_args = folded
        return ns, remaining


class _CliArgumentParser(argparse.ArgumentParser):
    def parse_known_args(
        self,
        *args: Any,
        **kwargs: Any,
    ) -> tuple[Any, list[str]]:
        ns, extras = super().parse_known_args(*args, **kwargs)
        merged: list[str] = []
        for attr in ("ext", "_ext_1", "_ext_2"):
            vals = getattr(ns, attr, None)
            if vals:
                merged.extend(vals)
            if attr != "ext" and hasattr(ns, attr):
                delattr(ns, attr)
        ns.ext = merged or None
        return ns, extras


def _add_common_flags(
    parser: argparse.ArgumentParser,
    *,
    suppress_defaults: bool = False,
    ext_dest: str = "ext",
) -> None:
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
        parser.add_argument(
            "--ext",
            dest=ext_dest,
            action="append",
            default=argparse.SUPPRESS,
            metavar="NAME",
            help="Explicitly load an installed extension by entry-point name",
        )
    else:
        parser.add_argument("--project", type=Path, default=Path("."), help="Project root folder")
        parser.add_argument("--state-dir", type=Path, default=None, help="Explicit state folder")
        parser.add_argument("--local", action="store_true", help="Use local-only mode")
        parser.add_argument("--json", action="store_true", help="Emit JSON output")
        parser.add_argument(
            "--ext",
            dest=ext_dest,
            action="append",
            default=None,
            metavar="NAME",
            help="Explicitly load an installed extension by entry-point name",
        )


def _add_subparser(
    subparsers: Any,
    name: str,
    *,
    help_text: str | None = None,
    depth: int = 1,
) -> argparse.ArgumentParser:
    kwargs: dict[str, Any] = {"allow_abbrev": False}
    if help_text is not None:
        kwargs["help"] = help_text
    subparser: argparse.ArgumentParser = subparsers.add_parser(name, **kwargs)
    _add_common_flags(subparser, suppress_defaults=True, ext_dest=f"_ext_{depth}")
    return subparser


def _add_setup_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--mode", choices=("project", "local"), default=None)
    parser.add_argument("--guard", choices=("strict", "soft", "off"), default="strict")
    parser.add_argument("--name", default=None)
    parser.add_argument("--kind", default=None)


def _add_handoff_subparsers(sub: Any) -> None:
    handoff_p = _add_subparser(sub, "handoff", help_text="Write, inspect, or close session handoffs")
    handoff_sub = handoff_p.add_subparsers(dest="handoff_action", required=True)
    write_p = _add_subparser(handoff_sub, "write", depth=2)
    write_p.add_argument("--from", dest="from_actor", required=True)
    write_p.add_argument("--to", dest="to_actor", default=None)
    write_p.add_argument("--summary", required=True)
    write_p.add_argument("--next", dest="next_steps", action="append", default=None)
    write_p.add_argument("--ref", dest="refs", action="append", default=None)
    write_p.add_argument("--branch", default=None)
    write_p.add_argument("--head", dest="head_commit", default=None)
    write_p.add_argument("--notes", default="")
    latest_p = _add_subparser(handoff_sub, "latest", depth=2)
    latest_p.add_argument("--to", dest="to_actor", default=None)
    latest_p.add_argument("--status", choices=("open", "done", "superseded"), default=None)
    list_p = _add_subparser(handoff_sub, "list", depth=2)
    list_p.add_argument("--status", choices=("open", "done", "superseded"), default=None)
    list_p.add_argument("--to", dest="to_actor", default=None)
    list_p.add_argument("--limit", type=int, default=20)
    read_p = _add_subparser(handoff_sub, "read", depth=2)
    read_p.add_argument("handoff_id")
    close_p = _add_subparser(handoff_sub, "close", depth=2)
    close_p.add_argument("handoff_id")
    close_p.add_argument("--status", choices=("done", "superseded"), default="done")


def build_parser() -> argparse.ArgumentParser:
    parser = _CliArgumentParser(
        prog="sk8r",
        description="sk8r project continuity CLI",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"sk8r {__version__}")
    _add_common_flags(parser)

    sub = parser.add_subparsers(
        dest="command",
        required=True,
        parser_class=argparse.ArgumentParser,
    )

    setup_p = _add_subparser(sub, "setup", help_text="Plan, check, or apply project setup")
    setup_sub = setup_p.add_subparsers(dest="setup_action", required=True)
    for action in ("plan", "check"):
        action_p = _add_subparser(setup_sub, action, depth=2)
        _add_setup_flags(action_p)
    apply_p = _add_subparser(setup_sub, "apply", depth=2)
    _add_setup_flags(apply_p)
    apply_p.add_argument("--yes", action="store_true")
    apply_p.add_argument("--dry-run", action="store_true")
    apply_p.add_argument("--allow-external", action="store_true")
    apply_p.add_argument("--expect-digest", default=None)

    doctor_p = _add_subparser(sub, "doctor", help_text="Run read-only project health checks")
    doctor_p.add_argument("--quick", action="store_true")
    context_p = _add_subparser(sub, "context", help_text="Show compact read-only project briefing")
    context_p.add_argument("--log-limit", type=int, default=DEFAULT_LOG_LIMIT)
    context_p.add_argument("--handoff-limit", type=int, default=DEFAULT_HANDOFF_LIMIT)
    context_p.add_argument("--health-limit", type=int, default=DEFAULT_HEALTH_LIMIT)
    context_p.add_argument("--to", dest="to_actor", default=None)
    context_p.add_argument("--no-health", action="store_true")

    guard_p = _add_subparser(sub, "guard", help_text="Verify project agreement and write guard rules")
    guard_sub = guard_p.add_subparsers(dest="guard_action", required=True)
    guard_check_p = _add_subparser(guard_sub, "check", depth=2)
    guard_check_p.add_argument("--model", default=None)
    guard_check_p.add_argument("--path", default=None)

    status_p = _add_subparser(sub, "status", help_text="Show Git worktree or workspace summary")
    status_p.add_argument("--workspace", nargs="?", const="", default=None, metavar="PATH")

    commit_p = _add_subparser(sub, "commit", help_text="Make a safe local Git commit")
    commit_p.add_argument("-m", "--message", required=True)
    commit_p.add_argument("--path", action="append", default=None)
    commit_p.add_argument("--author-name", default=None)
    commit_p.add_argument("--author-email", default=None)
    commit_p.add_argument("--yes", action="store_true")
    commit_p.add_argument("--dry-run", action="store_true")

    ext_p = _add_subparser(sub, "ext", help_text="Inspect or run explicitly loaded extensions")
    ext_sub = ext_p.add_subparsers(
        dest="ext_action",
        required=True,
        parser_class=_ExtSubParser,
    )
    _add_subparser(ext_sub, "list", depth=2)
    ext_run_p = ext_sub.add_parser("run", allow_abbrev=False, is_ext_run=True)
    _add_common_flags(ext_run_p, suppress_defaults=True, ext_dest="_ext_2")
    ext_run_p.add_argument("cmd_name")
    ext_run_p.add_argument("cmd_args", nargs="*")

    docs_p = _add_subparser(sub, "docs", help_text="Browse packaged offline documentation")
    docs_sub = docs_p.add_subparsers(dest="docs_action", required=True)
    _add_subparser(docs_sub, "list", depth=2)
    docs_read_p = _add_subparser(docs_sub, "read", depth=2)
    docs_read_p.add_argument("topic")

    pulse_p = _add_subparser(sub, "pulse", help_text="Read or update the plan Pulse")
    pulse_sub = pulse_p.add_subparsers(dest="pulse_action", required=True)
    pulse_read_p = _add_subparser(pulse_sub, "read", depth=2)
    pulse_read_p.add_argument("--chat-id", default="default")
    pulse_read_p.add_argument("--new-chat", action="store_true")
    pulse_set_p = _add_subparser(pulse_sub, "set", depth=2)
    progress_group = pulse_set_p.add_mutually_exclusive_group()
    progress_group.add_argument("--in-progress", action="append", default=None)
    progress_group.add_argument("--clear-in-progress", action="store_true")
    next_group = pulse_set_p.add_mutually_exclusive_group()
    next_group.add_argument("--next", dest="next_step", default=None)
    next_group.add_argument("--clear-next", action="store_true")

    log_p = _add_subparser(sub, "log", help_text="Read or append project log entries")
    log_sub = log_p.add_subparsers(dest="log_action", required=True)
    log_read_p = _add_subparser(log_sub, "read", depth=2)
    log_read_p.add_argument("--limit", type=int, default=20)
    log_append_p = _add_subparser(log_sub, "append", depth=2)
    log_append_p.add_argument("message")
    log_append_p.add_argument("--actor", default="sk8r")

    _add_handoff_subparsers(sub)

    undo_p = _add_subparser(sub, "undo", help_text="List, preview, or restore undo history")
    undo_sub = undo_p.add_subparsers(dest="undo_action", required=True)
    _add_subparser(undo_sub, "list", depth=2)
    _add_subparser(undo_sub, "preview", depth=2)
    undo_restore_p = _add_subparser(undo_sub, "restore", depth=2)
    undo_restore_p.add_argument("--yes", action="store_true")
    undo_restore_p.add_argument("--dry-run", action="store_true")
    undo_restore_p.add_argument("--expect-digest", default=None)
    undo_resolve_p = _add_subparser(undo_sub, "resolve", depth=2)
    resolve_group = undo_resolve_p.add_mutually_exclusive_group()
    resolve_group.add_argument("--id", dest="record_ids", action="append", default=None)
    resolve_group.add_argument("--all", dest="resolve_all", action="store_true")
    undo_resolve_p.add_argument("--yes", action="store_true")
    undo_resolve_p.add_argument("--dry-run", action="store_true")
    undo_resolve_p.add_argument("--expect-digest", default=None)

    return parser
