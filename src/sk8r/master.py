"""Choosing a project's master model and its other models (Step 8.9, D54).

The master is ``[agents] lead``; every chosen model becomes a ``[teammates]`` entry. The list
holds common models only and is not a limit: other names are accepted, such as a local model's.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sk8r.config import Config
from sk8r.instructions import block_span
from sk8r.tomlwriter import toml_string

MASTER_ROLE = "Master: owns the plan and reviews the other models' work"
_TRIES = 5
_LINES = re.compile(rb"^(?:Master|Other models): [^\n]*\n", re.MULTILINE)
_START_HERE = (b"<!-- sk8r:start-here -->", b"<!-- /sk8r:start-here -->")


@dataclass(frozen=True)
class Model:
    """A model as the project records it; ``email`` is for its commit trailer."""

    identifier: str
    name: str
    maker: str
    email: str | None = None


# Identifiers checked on the makers' own pages on 2026-12-03; review the list at each release.
COMMON = (
    Model("claude-opus-5-5", "Claude Opus 5.5", "Anthropic", "noreply@anthropic.com"),
    Model("claude-sonnet-5-5", "Claude Sonnet 5.5", "Anthropic", "noreply@anthropic.com"),
    Model("claude-haiku-5-5", "Claude Haiku 5.5", "Anthropic", "noreply@anthropic.com"),
    Model("gpt-6.2-astra", "GPT-6.2 Astra", "OpenAI", "noreply@openai.com"),
    Model("gpt-6.2-sol", "GPT-6.2 Sol", "OpenAI", "noreply@openai.com"),
    Model("gemini-4-hydrogen", "Gemini 4 Hydrogen", "Google"),
    Model("grok-4.7", "Grok 4.7", "xAI"),
)


def model(name: str) -> Model:
    """The common model with this identifier or name, or a custom one; ``ValueError`` when unusable."""
    name = unicodedata.normalize("NFC", name).strip(" ")
    for item in COMMON:
        if name.casefold() in (item.identifier, item.name.casefold()):
            return item
    # The name is written into the plan's `assigned_to` fields, a Markdown table and TOML (D60).
    usable = all(c in " ._:/@+-" or c.isalnum() or unicodedata.category(c) in ("Mn", "Mc") for c in name)
    if not name[:1].isalnum() or not usable or "  " in name or len(name) > 100:
        raise ValueError(
            f"{name!r} is not a usable model name: start with a letter or digit, then use letters of any language, "
            "digits, single spaces and . _ : / @ + - (100 characters at most), for example qwen3:8b."
        )
    return Model(name, name, "Custom or local")


def parse_model_choices(masters: list[str] | None, others: list[str] | None) -> tuple[Model | None, list[Model]]:
    """Validate the shared adoption flags for one master and any number of other models."""
    if masters and len(masters) > 1:
        raise ValueError("A project has one master: pass --master once, and --model for each other model.")
    return model(masters[0]) if masters else None, [model(name) for name in others or []]


def _menu() -> str:
    lines = [f"  {number}. {item.name}" for number, item in enumerate(COMMON, 1)]
    return "\n".join([*lines, f"  {len(COMMON) + 1}. Another or local model (type its name)"])


def _pick(answer: str, ask: Callable[[str], str]) -> Model:
    """One answer: a number from the menu, or a common model's identifier or name."""
    answer = answer.strip()
    if answer == str(len(COMMON) + 1):
        return model(ask("Model name: "))
    if answer.isdecimal() and 1 <= int(answer) <= len(COMMON):
        return COMMON[int(answer) - 1]
    for item in COMMON:
        if answer.casefold() in (item.identifier, item.name.casefold()):
            return item
    raise ValueError(f"{answer!r} is not in the list. Type a number from 1 to {len(COMMON) + 1}.")


def _answers(
    prompt: str, ask: Callable[[str], str], say: Callable[[str], None], *, several: bool = False
) -> list[Model]:
    """Ask until the answer is usable; Enter gives none, and repeated unusable answers stop."""
    for _ in range(_TRIES):
        answer = ask(prompt)
        if not answer.strip():
            return []
        try:
            return [_pick(part, ask) for part in (answer.split(",") if several else [answer]) if part.strip()]
        except ValueError as exc:
            say(str(exc))
    raise ValueError("No usable answer. Nothing written; run the command again or pass --master NAME.")


def ask_models(
    ask: Callable[[str], str],
    say: Callable[[str], None],
    master: Model | None = None,
    others: list[Model] | None = None,
) -> tuple[Model | None, list[Model]]:
    """Ask for the one master, then for the other models, unless already given. Enter skips either question."""
    if master is None:
        say("Which model is the master for this project? It owns the plan and reviews the others' work.")
        say(_menu())
        chosen = _answers("Pick one (Enter to skip): ", ask, say)
        if not chosen:
            return None, others or []
        master = chosen[0]
    say(f"Master: {master.name}")
    if others:
        return master, others
    say("Which other models will work on this project?")
    say(_menu())
    return master, _answers("Numbers, separated by commas (Enter for none): ", ask, say, several=True)


def teammate_tables(data: dict[str, Any], master: Model | None, others: list[Model]) -> str:
    """TOML for the chosen models that ``data`` (the parsed ``sk8r.toml``) does not have yet."""
    existing = data.get("teammates", {})
    known = {str(item.get("model") or key) for key, item in existing.items() if isinstance(item, dict)}
    keys = {key.casefold() for key in existing}
    text = ""
    for item in ([master] if master else []) + others:
        if item.identifier in known:
            continue
        known.add(item.identifier)
        base = re.sub(r"[^A-Za-z0-9_-]+", "-", item.identifier).strip("-_") or "model"
        key, number = base, 2
        while key.casefold() in keys:
            key, number = f"{base}-{number}", number + 1
        keys.add(key.casefold())
        text += f"\n[teammates.{key}]\n"
        values = [("display_name", item.name), ("model", item.identifier), ("maker", item.maker)]
        values += [("role", MASTER_ROLE)] if item is master else []
        values += [("email", item.email)] if item.email else []
        text += "".join(f"{name} = {toml_string(value)}\n" for name, value in values)
    return text


def master_lines(config: Config) -> bytes:
    """The start-here lines naming the master and the other active models; empty without a master."""
    lead = config.agents.lead if config.agents else None
    found = config.teammate(lead) if lead else None
    if found is None:
        return b""
    text = f"Master: {found[1].display_name} (`{lead}`). It owns the plan and reviews the other models' work.\n"
    others = [
        f"{m.display_name} (`{m.identifier(k)}`)" for k, m in config.teammates.items() if m.active and k != found[0]
    ]
    if others:
        text += f"Other models: {', '.join(others)}. Record what you did; ask before changing the plan's goals.\n"
    return text.encode()


def named_master(raw: bytes) -> bytes | None:
    """The master lines in ``raw``'s start-here block, or ``None`` when it has none."""
    span = block_span(raw, *_START_HERE)
    lines = _LINES.findall(raw[span[0] : span[1]].replace(b"\r\n", b"\n")) if span else []
    return b"".join(lines) or None


def without_master(raw: bytes) -> bytes:
    """``raw`` without the start-here block's master lines, once a team agreement names the lead."""
    span = block_span(raw, *_START_HERE)
    return raw[: span[0]] + _LINES.sub(b"", raw[span[0] : span[1]]) + raw[span[1] :] if span else raw
