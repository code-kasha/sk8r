"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from itertools import product
from math import prod
from pathlib import Path

from sk8r.guard.commands import expand, git_handler, handlers, ps_handlers, wrappers
from sk8r.guard.commands.tokens import VARIABLE, Token

_FIRST_VALUE_COMMANDS = ps_handlers.PS_RENAME | {"trap"}

ScriptValues = tuple[dict[str, tuple[str, ...]], list[Path | None]]


def split_script_values(
    tokens: list[Token], state: handlers.CommandState, *, cmd_mode: bool
) -> list[ScriptValues] | None:
    powershell = state.shell == "powershell"
    choices: dict[str, tuple[str, ...]] = {}
    seen: list[str] = []
    has_choice = has_text = names_folder = False
    for tok in tokens:
        if tok.operator:
            continue
        values = expand.expand_vars(
            tok.text, state.env, state.cwds, powershell=powershell, cmd_mode=cmd_mode
        ) if VARIABLE in tok.text or cmd_mode else (tok.text,)
        seen.extend(values)
        if len(values) < 2:
            continue
        has_choice = True
        has_text |= any(len(value.split()) > 1 for value in values)
        names = expand.variable_names(tok.text, powershell=powershell)
        choices.update({name: state.env[name] for name in names if len(state.env.get(name, ())) > 1})
        names_folder |= bool(names & {"PWD", "pwd"}) or (cmd_mode and "%cd%" in tok.text.lower())
    commands = {handlers.cmd_name(value, powershell=powershell) for value in seen}
    reads_text = ("env" in commands and any(wrappers.ENV_TEXT_RE.match(value) for value in seen)) or (
        bool(commands & git_handler.GIT_COMMANDS)
        and any(v == "foreach" or v == "-x" or v.startswith("--exec") for v in seen)
    )
    is_script = has_text and (reads_text or commands & handlers.SHELLS)
    if not has_choice or not (is_script or commands & _FIRST_VALUE_COMMANDS):
        return None
    folders = [[cwd] for cwd in state.cwds] if names_folder else [state.cwds]
    total = prod(len(values) for values in choices.values()) * len(folders)
    if not 1 < total <= expand.MAX_EXPANSIONS:
        return []
    return [
        ({**state.env, **{name: (value,) for name, value in zip(choices, picked, strict=True)}}, folder)
        for picked in product(*choices.values())
        for folder in folders
    ]
