"""
Written by: GPT-6.3 Astra
Reviewed by: Claude Opus 5.6, Gemini Helium, Claude Opus 5.6, Gemini 4 Neon, Claude Opus 5.6, Gemini 4 Neon, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/trucks/t3.md
"""

import json
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

from sk8r.crewmate.store import ConversationMap, project_map


def thread_uri(link: str) -> str:
    match = re.fullmatch(
        r"\[((?:\\[\\\[\]]|\\(?![\\\[\]])|[^\[\]\\])+)\]"
        r"\((t3-thread://v2/[^/\\\s()\[\]]+/[^/\\\s()\[\]]+)\)", link
    )
    if not match or not match[1].strip() or link.splitlines() != [link] or "\x00" in link:
        raise ValueError("Expected a single T3 thread link.")
    return match[2]


def execute(history: ConversationMap, action: str, *, link: str = "", **fields):
    if action == "search":
        if fields.get("since"):
            fields["since"] = date.fromisoformat(fields["since"]).isoformat()
        return history.find(**fields)
    uri = thread_uri(link)
    if action == "remember":
        origin = fields.pop("origin")
        history.remember(
            client="t3", parent=thread_uri(origin), parent_link=origin, uri=uri, link=link, **fields
        )
    elif action == "reply":
        text = fields["contribution"]
        if not isinstance(text, str) or not text.strip() or "\x00" in text:
            raise ValueError("Expected a short contribution.")
        if len(text) > 2000:
            text = text.strip()[:1960].rstrip() + "… [Full answer in T3]"
        history.update(uri, contribution=text)
    elif action == "visit":
        history.update(uri)
    elif action in ("tree", "origin"):
        return history.trace(uri, descendants=action == "tree")
    else:
        raise ValueError("Unknown history action.")
    return {"link": link, "action": action}


if __name__ == "__main__":
    try:
        history = ConversationMap(project_map(Path.cwd()))
        print(json.dumps(execute(history, **json.load(sys.stdin.buffer))))
    except (KeyError, TypeError, ValueError, AttributeError, OSError, sqlite3.Error) as error:
        sys.exit(str(error))
