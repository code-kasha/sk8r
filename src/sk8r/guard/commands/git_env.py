"""
Written by: Claude Opus 5.6
Reviewed by: Pending review
Date: 2026-12-26
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re

from sk8r.guard.commands import handlers
from sk8r.guard.commands.tokens import UNKNOWN

_KEY_NAME_RE = re.compile(r"git_config_key_\d+")
_FILE_NAMES = frozenset({"git_config_global", "git_config_system"})
_NO_FILE = frozenset({"", "/dev/null", "nul"})


def moves_work_tree(setting: str | None) -> bool:
    key = (setting or "").partition("=")[0].strip().lower()
    return key == "core.worktree" or key.startswith(("include.", "includeif."))


def _known_values(state: handlers.CommandState) -> dict[str, tuple[str, ...]]:
    powershell = state.shell == "powershell"
    if powershell:
        return {name[4:]: values for name, values in state.env.items() if name.startswith("env:")}
    known = dict(state.env)
    for word in state.prefix:
        if match := handlers.ASSIGN_RE.match(word):
            known[match.group(1)] = (match.group(2),)
    return known


def git_env_value(state: handlers.CommandState, name: str) -> str | None:
    values = _known_values(state).get(name.lower() if state.shell == "powershell" else name)
    return (values[0] if len(values) == 1 else UNKNOWN) if values else None


def env_moves_work_tree(state: handlers.CommandState) -> bool:
    for name, values in _known_values(state).items():
        low = name.lower()
        for value in values:
            text = value.strip().lower()
            if _KEY_NAME_RE.fullmatch(low) and (UNKNOWN in value or moves_work_tree(value)):
                return True
            if low == "git_config_parameters" and (UNKNOWN in value or "core.worktree" in text or "include" in text):
                return True
            if low in _FILE_NAMES and text not in _NO_FILE:
                return True
    return False
