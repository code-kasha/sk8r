"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/INDEX.md
"""

from __future__ import annotations

from importlib import resources
from importlib.resources.abc import Traversable


def docs_root() -> Traversable:
    return resources.files("sk8r.docs")


def _walk_topics(node: Traversable, prefix: str, out: list[str]) -> None:
    for child in node.iterdir():
        rel = f"{prefix}/{child.name}" if prefix else child.name
        if child.is_dir():
            if child.name != "__pycache__":
                _walk_topics(child, rel, out)
        elif child.is_file() and child.name.endswith(".md"):
            out.append(rel)


def list_topics() -> tuple[str, ...]:
    topics: list[str] = []
    _walk_topics(docs_root(), "", topics)
    return tuple(sorted(topics))


def read(topic: str) -> str:
    if not topic or topic.startswith("/") or "\\" in topic or "\x00" in topic:
        raise ValueError(f"Invalid doc topic: {topic!r}")
    parts = topic.split("/")
    if any(part in ("", ".", "..") or ":" in part for part in parts):
        raise ValueError(f"Invalid doc topic: {topic!r}")
    node = docs_root()
    for part in parts:
        node = node.joinpath(part)
    if not node.is_file():
        raise FileNotFoundError(f"Doc topic not found: {topic}")
    return node.read_text(encoding="utf-8")


__all__ = ["docs_root", "list_topics", "read"]
