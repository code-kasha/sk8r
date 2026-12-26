"""
Written by: Claude Opus 5.6
Reviewed by: GPT-6.2 Sol
Date: 2026-12-26
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
import shlex

from sk8r.guard.commands import handlers
from sk8r.guard.commands.tokens import UNKNOWN

GLOBAL_ARG_FLAGS = frozenset({
    "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--attr-source", "--config-env",
})
_KEY_NAME_RE = re.compile(r"git_config_key_(\d+)")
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


def _config_count(known: dict[str, tuple[str, ...]]) -> int | None:
    values = [value for name, found in known.items() if name.lower() == "git_config_count" for value in found]
    return max(map(int, values)) if values and all(value.isdecimal() for value in values) else None


def _parameters_move_work_tree(value: str) -> bool:
    try:
        return UNKNOWN in value or any(moves_work_tree(setting) for setting in shlex.split(value))
    except ValueError:
        return True


def env_moves_work_tree(state: handlers.CommandState) -> bool:
    known = _known_values(state)
    count = _config_count(known)
    for name, values in known.items():
        low = name.lower()
        if (match := _KEY_NAME_RE.fullmatch(low)) and (count is None or int(match.group(1)) < count):
            if any(UNKNOWN in value or moves_work_tree(value) for value in values):
                return True
        elif (low == "git_config_parameters" and any(map(_parameters_move_work_tree, values))) or (
            low in _FILE_NAMES and any(value.strip().lower() not in _NO_FILE for value in values)
        ):
            return True
    return False


def nickname_texts(args: list[str]) -> list[str]:
    texts: list[str] = []
    idx = 0
    while idx < len(args) and args[idx].startswith("-"):
        flag, setting = args[idx], ""
        if flag in ("-C", "-c") or flag in GLOBAL_ARG_FLAGS:
            idx += 1
            setting = args[idx] if flag == "-c" and idx < len(args) else ""
        elif flag.startswith("-c"):
            setting = flag[2:]
        if setting.lower().startswith("alias."):
            texts.append(setting.partition("=")[2])
        idx += 1
    if args[idx : idx + 1] and args[idx].lower() == "config":
        key = next((i for i in range(idx + 1, len(args)) if args[i].lower().startswith("alias.")), len(args))
        texts += args[key + 1 :]
    return [text.lstrip("! ") for text in texts]
