"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra
Date: 2026-12-26
Docs: src/sk8r/docs/code/mcp.md
"""

from __future__ import annotations

from typing import Any

from sk8r import docs as sk8r_docs
from sk8r.context import MAX_IDENTIFIER_CHARS, clip_text
from sk8r.core.project import Project
from sk8r.mcp.protocol import (
    ERR_INVALID_PARAMS,
    RpcError,
    ToolResult,
    read_opt_enum,
    read_opt_int,
    read_opt_str,
    reject_unknown_keys,
)
from sk8r.mcp.read_helpers import (
    DEFAULT_DOC_MAX_CHARS,
    MAX_DOC_MAX_CHARS,
    MCP_SCHEMA_VERSION,
    MIN_DOC_MAX_CHARS,
)

_DOCS_KEYS = frozenset({"action", "topic", "max_chars"})
_DOCS_ACTIONS = frozenset({"list", "read"})


def run_sk8r_docs(_project: Project, arguments: dict[str, Any]) -> ToolResult:
    reject_unknown_keys(arguments, _DOCS_KEYS, "sk8r_docs")
    default_action = "read" if ("topic" in arguments and arguments["topic"] is not None) else "list"
    action = read_opt_enum(arguments, "action", choices=_DOCS_ACTIONS, default=default_action)

    if action == "list":
        for forbidden in ("topic", "max_chars"):
            if forbidden in arguments and arguments[forbidden] is not None:
                raise RpcError(
                    ERR_INVALID_PARAMS,
                    f"Invalid params: `{forbidden}` cannot be used with `action='list'`.",
                )
        topics = sk8r_docs.list_topics()
        return ToolResult(
            payload={
                "schema_version": MCP_SCHEMA_VERSION,
                "action": "list",
                "count": len(topics),
                "topics": list(topics),
            }
        )

    topic = read_opt_str(arguments, "topic", max_chars=MAX_IDENTIFIER_CHARS)
    if topic is None:
        raise RpcError(ERR_INVALID_PARAMS, "Invalid params: `topic` is required for `action='read'`.")
    max_chars = read_opt_int(
        arguments,
        "max_chars",
        default=DEFAULT_DOC_MAX_CHARS,
        minimum=MIN_DOC_MAX_CHARS,
        maximum=MAX_DOC_MAX_CHARS,
    )
    parts = topic.split("/")
    if (
        topic.startswith("/")
        or "\\" in topic
        or "\x00" in topic
        or not topic.endswith(".md")
        or any(part in ("", ".", "..") or ":" in part for part in parts)
    ):
        return ToolResult(is_error=True, text="Invalid doc topic.")

    allowed = set(sk8r_docs.list_topics())
    if topic not in allowed:
        return ToolResult(is_error=True, text=f"Doc topic not found: {clip_text(topic, 120)[0]}")

    full_text = sk8r_docs.read(topic)
    truncated = len(full_text) > max_chars
    content = full_text[:max_chars] if truncated else full_text
    return ToolResult(
        payload={
            "schema_version": MCP_SCHEMA_VERSION,
            "action": "read",
            "topic": topic,
            "total_chars": len(full_text),
            "truncated": truncated,
            "content": content,
        }
    )
