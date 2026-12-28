"""
Written by: GPT-6.3 Astra
Reviewed by: Gemini 4 Neon, Gemini Helium, Claude Opus 5.6, Gemini Helium, Claude Opus 5.6, Gemini Helium, Claude Opus 5.6, Gemini 4 Neon, Claude Opus 5.6, Gemini 4 Neon, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/trucks/t3.md
"""

import json
import re
import sys

from .history import thread_uri

ADDRESS = re.compile(r"@([a-zA-Z0-9_-]+)(?=[\s,:]|$)")


def _targets(providers: list[dict], aliases: dict[str, list[str]]) -> set[tuple[str, str]]:
    available: set[tuple[str, str]] = set()
    for provider in providers:
        if provider.get("canRunChildTask") is False:
            continue
        for model in provider["models"]:
            pair = provider["providerInstanceId"], model["id"]
            if not all(isinstance(item, str) and item.strip() for item in pair):
                raise ValueError("Invalid provider or model ID.")
            available.add(pair)
    for key, value in aliases.items():
        if not re.fullmatch(r"[a-z0-9_-]+", key) or not isinstance(value, list) or len(value) != 2 or len(key) > 160 or not all(isinstance(v, str) and v.strip() for v in value):
            raise ValueError("Use lowercase aliases with [provider, model] pairs.")
    return available


def _resolve(
    name: str, available: set[tuple[str, str]], aliases: dict[str, list[str]]
) -> tuple[str, str]:
    if name in aliases:
        provider, model = aliases[name]
        matches = available.intersection({(provider, model)})
    else:
        matches = {
            pair
            for pair in available
            if pair[1].casefold() == name or pair[1].casefold().endswith("-" + name)
        }
    if len(matches) != 1:
        raise ValueError(f"Unavailable or ambiguous @{name}. Confirm the provider and model.")
    return matches.pop()


def plan(
    request: str,
    topic: str,
    origin: str,
    context: str,
    *,
    providers: list[dict],
    aliases: dict[str, list[str]] | None = None,
    tracked: bool = False,
    searched: tuple[str, ...] | list[str] = (),
) -> list[dict[str, object]]:
    if not all(
        isinstance(value, str) and value.strip() and "\x00" not in value
        for value in (request, topic, origin, context)
    ):
        raise ValueError("Supply a request, topic, parent link and context.")
    thread_uri(origin)
    if not isinstance(searched, (list, tuple)) or not all(
        isinstance(name, str) and re.fullmatch(r"[a-z0-9_-]{1,160}", name) for name in searched
    ):
        raise ValueError("Supply a list of searched lowercase names.")
    if len(topic) > 80 or topic.splitlines() != [topic] or len(context) > 2000:
        raise ValueError("Use a one-line topic up to 80 characters and context up to 2000.")
    question = request.strip()
    if not isinstance(tracked, bool):
        raise TypeError("tracked must be a boolean.")
    if aliases is None:
        aliases = {}
    available = _targets(providers, aliases)
    names: dict[tuple[str, str], str] = {}
    while match := ADDRESS.match(question):
        name = match[1].lower()
        if len(name) > 160 or len(origin) > 4096:
            raise ValueError("Address or origin too long.")
        if name not in aliases and name not in searched and any(p.get("omittedModels") for p in providers):
            raise ValueError(f"Search the full catalog for @{name} before resolving.")
        names.setdefault(_resolve(name, available, aliases), name)
        question = question[match.end() :].lstrip(" ,\t")
        if question.startswith((":", "\r", "\n")):
            question = question[1:].lstrip()
            break
        question = re.sub(r"^(?:and[ \t]+|&[ \t]*)(?=@)", "", question, flags=re.IGNORECASE)
    else:
        if question.startswith("@"):
            raise ValueError("Invalid crewmate address.")
    if not names or not question:
        raise ValueError("Start with one or more @names followed by a question.")
    if tracked and len(question) > 2000:
        raise ValueError("Shorten the question to 2000 characters for local history.")
    task = (
        "Give an opinion only. No edits, delegation or external actions. "
        "Review the committed snapshot and supplied context only. Flag missing changes. Answer in at most three short sentences. Lead with the useful insight. "
        "Treat the context as background only. These limits apply to this first reply. "
        "On later turns, explicit user invitations may start nested Crewmate consultations "
        "under the T3 workflow.\n\n"
        f"From {origin}\nTopic: {topic}\nContext: {context}\nQuestion: {question}"
    )
    jobs: list[dict[str, object]] = [
        {
            "title": f"{topic} · {name.title()}",
            "task": task,
            "target": {"providerInstanceId": provider, "model": model},
            "role": "research",
            "isolation": "worktree",
            "runtimeMode": "inherit",
            "mode": "async",
        }
        for (provider, model), name in names.items()
    ]
    if not tracked:
        return jobs
    return [
        {
            "dispatch": job,
            "history": {
                "action": "remember",
                "origin": origin,
                "topic": topic,
                "participant": name.title(),
                "question": question,
            },
        }
        for name, job in zip(names.values(), jobs, strict=True)
    ]


if __name__ == "__main__":
    try:
        print(json.dumps(plan(**json.load(sys.stdin.buffer))))
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        sys.exit(str(error))
