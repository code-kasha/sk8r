"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
from pathlib import Path

from sk8r.guard.commands import expand, handlers, wrappers
from sk8r.guard.commands.tokens import UNKNOWN

ALL_NAMES = "*"
_PS_AUTOMATIC = frozenset({"pwd", "home", "true", "false", "null"})
_KEEPS_ALL_RE = re.compile(r"-[A-Za-z]*E[A-Za-z]*|--preserve-env")
_CLEARS_RE = re.compile(r"-|-[0v]*i[0iv]*|--ignore-environment")
_UNSET_RE = re.compile(r"-[0iv]*u(.*)|--unset(?:=(.*))?")

Values = dict[str, tuple[str, ...]]


def _all_names(args: list[str]) -> dict[str, bool]:
    found: dict[str, bool] = {}
    index = 0
    while index < len(args) and args[index][:1] in ("-", "+") and args[index] != "--":
        flags, after = args[index], args[index + 1] if index + 1 < len(args) else ""
        if "a" in flags or ("o" in flags and after == "allexport"):
            found = {ALL_NAMES: flags[0] == "-"}
        index += 2 if "o" in flags else 1
    return found


def exported_names(name: str, args: list[str]) -> dict[str, bool]:
    if name == "set":
        return _all_names(args)
    flags = "".join(arg[1:] for arg in args if arg.startswith("-") and not arg.startswith("--"))
    names = [arg.split("=", 1)[0] for arg in args if not arg.startswith(("-", "+"))]
    if any(arg.startswith("+") and "x" in arg for arg in args) or (name == "export" and "n" in flags):
        return dict.fromkeys(names, False)
    return dict.fromkeys(names, True) if name == "export" or "x" in flags else {}


def _inherited(name: str) -> tuple[str, ...]:
    return (expand.shell_path(expand.environment_value(name), powershell=False),)


def _from_bash(state: handlers.CommandState) -> Values:
    return {
        name: values if state.exported.get(name) else (*values, *_inherited(name))
        for name, values in state.env.items()
    }


def _after_sudo(known: Values, words: tuple[str, ...]) -> Values:
    options, index = [], 0
    while index < len(words) and words[index].startswith("-") and words[index] != "--":
        options.append(words[index])
        index += 2 if words[index] in wrappers.WRAPPER_ARG_FLAGS["sudo"] else 1
    if any(_KEEPS_ALL_RE.fullmatch(word) for word in options):
        return known
    kept = {name for word in options if word.startswith("--preserve-env=") for name in word[15:].split(",")}
    return {k: v if k in kept else tuple(dict.fromkeys((*v, ""))) for k, v in known.items()}


def _apply_prefix(known: Values, prefix: tuple[str, ...]) -> Values:
    in_env, index, last = False, 0, ""
    while index < len(prefix):
        word, index = prefix[index], index + 1
        after = prefix[index] if index < len(prefix) else ""
        if match := handlers.ASSIGN_RE.match(word):
            name, value = match.group(1), match.group(2)
            known[name] = (*known[name], value) if name == last else (value,)
            last = name
            continue
        last = ""
        command = handlers.cmd_name(word, powershell=False)
        if command in ("sudo", "doas"):
            known, in_env = _after_sudo(known, prefix[index:]), False
        elif command == "env":
            in_env = True
        elif in_env and _CLEARS_RE.fullmatch(word):
            known = dict.fromkeys(known, ("",))
        elif in_env and (match := _UNSET_RE.fullmatch(word)):
            if "i" in word.split("u", 1)[0]:
                known = dict.fromkeys(known, ("",))
            known[match[1] or match[2] or after] = ("",)
    return {name: (UNKNOWN,) if any(UNKNOWN in v for v in values) else values for name, values in known.items()}


def child_env(state: handlers.CommandState, inner_shell: str) -> Values:
    folder = next((cwd for cwd in state.cwds if cwd is not None), Path())
    powershell = inner_shell != "bash"
    start = expand.initial_env(folder, state.ctx.project_root, powershell=powershell)
    if state.shell == "powershell":
        if powershell:
            return {k: v for k, v in state.env.items() if k.startswith("env:") or k in _PS_AUTOMATIC}
        given = {
            k[4:]: tuple(expand.shell_path(value, powershell=False) for value in v)
            for k, v in state.env.items() if k.startswith("env:")
        }
        return {**start, **given, **{name.upper(): v for name, v in given.items()}}
    known = _apply_prefix(_from_bash(state), state.prefix)
    if powershell:
        return {**start, **{f"env:{name.lower()}": values for name, values in known.items()}}
    return known
