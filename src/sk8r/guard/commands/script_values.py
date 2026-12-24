"""
Written by: Claude Opus 5.6
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
from itertools import product
from math import prod

from sk8r.guard.commands import expand, handlers
from sk8r.guard.commands.tokens import VARIABLE, Token

_ENV_TEXT_FLAGS = ("-S", "--split-string")
_VARIABLE_NAME_RE = re.compile(rf"{VARIABLE}([A-Za-z_]\w*)")


def split_script_values(
    tokens: list[Token], state: handlers.CommandState, *, cmd_mode: bool
) -> list[dict[str, tuple[str, ...]]] | None:
    powershell = state.shell == "powershell"
    choices: dict[str, tuple[str, ...]] = {}
    seen: list[str] = []
    for tok in tokens:
        if tok.operator:
            continue
        values = (tok.text,) if VARIABLE not in tok.text else expand.expand_vars(
            tok.text, state.env, state.cwds, powershell=powershell, cmd_mode=cmd_mode
        )
        seen.extend(values)
        if len(values) > 1 and any(len(value.split()) > 1 for value in values):
            for name in _VARIABLE_NAME_RE.findall(tok.text.lower() if powershell else tok.text):
                if len(state.env.get(name, ())) > 1:
                    choices[name] = state.env[name]
    names = {handlers.cmd_name(value, powershell=powershell) for value in seen}
    reads_text = "env" in names and any(value.startswith(_ENV_TEXT_FLAGS) for value in seen)
    if not choices or not (reads_text or names & handlers.SHELLS):
        return None
    if prod(len(values) for values in choices.values()) > expand.MAX_EXPANSIONS:
        return []
    return [
        {**state.env, **{name: (value,) for name, value in zip(choices, picked, strict=True)}}
        for picked in product(*choices.values())
    ]
