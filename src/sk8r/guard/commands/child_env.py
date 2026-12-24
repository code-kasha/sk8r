"""
Written by: Claude Opus 5.6
Reviewed by: pending
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import re
from itertools import pairwise
from pathlib import Path

from sk8r.guard.commands import expand, handlers
from sk8r.guard.commands.tokens import UNKNOWN

ALL_NAMES = "*"
_PS_AUTOMATIC = frozenset({"pwd", "home", "true", "false", "null"})
_KEEPS_ALL_RE = re.compile(r"-[A-Za-z]*E[A-Za-z]*|--preserve-env")
_CLEARING_FLAGS = frozenset({"-", "-i", "--ignore-environment"})

Values = dict[str, tuple[str, ...]]


def exported_names(name: str, args: list[str], *, certain: bool) -> dict[str, bool]:
    flags = "".join(arg[1:] for arg in args if arg.startswith("-") and not arg.startswith("--"))
    if name == "set":
        return {ALL_NAMES: certain} if "a" in flags or "allexport" in args else {}
    if name != "export" and "x" not in flags:
        return {}
    keeps = certain and "n" not in flags
    return {arg.split("=", 1)[0]: keeps for arg in args if not arg.startswith("-")}


def _inherited(name: str) -> tuple[str, ...]:
    return (expand.shell_path(os.environ.get(name, ""), powershell=False),)


def _from_bash(state: handlers.CommandState) -> Values:
    return {
        name: values if state.exported.get(name, state.exported.get(ALL_NAMES)) else (*values, *_inherited(name))
        for name, values in state.env.items()
    }


def _apply_prefix(known: Values, prefix: tuple[str, ...]) -> Values:
    names = {handlers.cmd_name(word, powershell=False) for word in prefix}
    if names & {"sudo", "doas"} and not any(_KEEPS_ALL_RE.fullmatch(word) for word in prefix):
        kept = {name for word in prefix if word.startswith("--preserve-env=") for name in word[15:].split(",")}
        known = {k: v if k in kept else tuple(dict.fromkeys((*v, ""))) for k, v in known.items()}
    if "env" in names and _CLEARING_FLAGS & set(prefix):
        known = dict.fromkeys(known, ("",))
    removed = [word.split("=", 1)[1] for word in prefix if word.startswith("--unset=")]
    removed += [after for word, after in pairwise(prefix) if word in ("-u", "--unset")]
    if "env" in names:
        known.update(dict.fromkeys(removed, ("",)))
    given: dict[str, list[str]] = {}
    for word in prefix:
        if match := handlers.ASSIGN_RE.match(word):
            given.setdefault(match.group(1), []).append(match.group(2))
    known.update({name: (UNKNOWN,) if any(UNKNOWN in v for v in values) else tuple(values)
                  for name, values in given.items()})
    return known


def child_env(state: handlers.CommandState, inner_shell: str) -> Values:
    folder = next((cwd for cwd in state.cwds if cwd is not None), Path())
    powershell = inner_shell != "bash"
    start = expand.initial_env(folder, state.ctx.project_root, powershell=powershell)
    if state.shell == "powershell":
        if powershell:
            return {k: v for k, v in state.env.items() if k.startswith("env:") or k in _PS_AUTOMATIC}
        given = {k[4:]: v for k, v in state.env.items() if k.startswith("env:")}
        return {**{k: v for k, v in given.items() if k.upper() not in start}, **start}
    known = _apply_prefix(_from_bash(state), state.prefix)
    if powershell:
        return {**start, **{f"env:{name.lower()}": values for name, values in known.items()}}
    return known
