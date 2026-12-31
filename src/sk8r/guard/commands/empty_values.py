"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-29
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from dataclasses import replace

from sk8r.guard.commands import expand
from sk8r.guard.commands.tokens import Token
from sk8r.guard.models import GuardDecision

Values = dict[str, tuple[str, ...]]


def names_that_may_be_empty(tokens: list[Token], env: Values, *, powershell: bool) -> list[str]:
    names: set[str] = set()
    for tok in tokens:
        names |= expand.variable_names(tok.text, powershell=powershell)
    return sorted(name for name in names if len(env.get(name, ())) > 1 and "" in env[name])


def without_empty(env: Values, names: list[str]) -> Values:
    return {**env, **{name: tuple(value for value in env[name] if value) for name in names}}


def empty_value_decision(issue: GuardDecision, name: str, *, powershell: bool) -> GuardDecision:
    step = (
        f"Set `${name}` right before this command, or name the folder."
        if powershell
        else f"Write `${{{name}:?}}` so that the command stops when it's empty, or name the folder."
    )
    reason = f"`${name}` may be empty here, and then the command would delete or move something else."
    rule = "possibly_empty_variable_powershell" if powershell else "possibly_empty_variable_bash"
    return replace(issue, reason=reason, next_step=step, rule=rule)
