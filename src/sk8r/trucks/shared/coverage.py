"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Grok 4.5
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

from sk8r.trucks.shared.base import BaseTruck
from sk8r.trucks.shared.command_guard import CommandGuard
from sk8r.trucks.shared.edit_guard import EditGuard
from sk8r.trucks.shared.rule_watch import RuleWatch
from sk8r.trucks.shared.session_notes import SessionNotes

_RESPONSIBILITY = (
    "What stays your responsibility: The guard can be bypassed. A script or an unusual command "
    "can still change or delete your files, and the guard may not notice. Watch what your AI "
    "runs, and keep a backup outside the project. It's a helmet, not a wall."
)
_TRY_FIRST = (
    "Take your time: Try sk8r in a practice project first. Ask your AI to change `sk8r.toml` and "
    "see what happens. Once you know what it does and doesn't do, set it up your way."
)


def _start_note(truck: BaseTruck) -> str:
    if not isinstance(truck, (EditGuard, CommandGuard)):
        return ""
    kinds = ((EditGuard, "file edits"), (CommandGuard, "delete or move commands"))
    checked = " and ".join(words for kind, words in kinds if isinstance(truck, kind))
    if truck.blocks_without_hook:
        return f"If the guard can't start: {truck.title} blocks {checked} until it works again."
    return (
        f"If the guard can't start: {truck.title} lets {checked} through without a check. "
        "Run Doctor after every change to your setup."
    )


def missing_checks(truck: BaseTruck) -> tuple[str, ...]:
    found = []
    if not isinstance(truck, EditGuard):
        found.append(f"The guard doesn't check file edits in {truck.title}, so your AI can change any file.")
    if not isinstance(truck, CommandGuard):
        found.append(
            f"The guard doesn't check commands in {truck.title}, so a command can still change or delete any file."
        )
    if not isinstance(truck, RuleWatch):
        found.append("sk8r doesn't notice when a command changes your project's rules.")
    if not isinstance(truck, SessionNotes):
        found.append("sk8r doesn't give a new chat your project's notes.")
    return tuple(found)


def promise_lines(truck: BaseTruck) -> tuple[str, ...]:
    does = []
    if isinstance(truck, EditGuard):
        does.append("It checks file edits before they happen.")
    if isinstance(truck, CommandGuard):
        does.append(
            "It stops the usual commands that would delete or move your project or its Git history."
        )
    if isinstance(truck, RuleWatch):
        does.append(
            "If another command changes your project's rules, your AI is told to let you know."
        )
    checked = "What the guard does: " + " ".join((*does, *missing_checks(truck)))
    return tuple(filter(None, (checked, _start_note(truck), _RESPONSIBILITY, _TRY_FIRST)))
