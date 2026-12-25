"""
Written by: Claude Opus 5.6
Reviewed by: pending
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

_COMMANDS_CHECKED = (
    "What the guard does: It checks file edits before they happen. It stops the usual commands "
    "that would delete or move your project or its Git history. If another command changes your "
    "project's rules, your AI is told to let you know."
)
_RESPONSIBILITY = (
    "What stays your responsibility: The guard can be bypassed. A script or an unusual command "
    "can still change or delete your files, and the guard may not notice. Watch what your AI "
    "runs, and keep a backup outside the project. It's a helmet, not a wall."
)
_TRY_FIRST = (
    "Take your time: Try sk8r in a practice project first. Ask your AI to change `sk8r.toml` and "
    "see what happens. Once you know what it does and doesn't do, set it up your way."
)


def promise_lines(tool: str, *, checks_commands: bool, blocks_without_hook: bool) -> tuple[str, ...]:
    checked = _COMMANDS_CHECKED if checks_commands else (
        f"What the guard does: It checks file edits before they happen. In {tool}, it doesn't "
        "check commands, so a command can still change or delete any file."
    )
    without_hook = (
        f"If the guard can't start: {tool} blocks file edits until it works again."
        if blocks_without_hook
        else f"If the guard can't start: {tool} lets file edits through without a check. "
        "Run Doctor after every change to your setup."
    )
    return checked, without_hook, _RESPONSIBILITY, _TRY_FIRST
