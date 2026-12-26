"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra
Date: 2026-12-26
Docs: src/sk8r/docs/code/mcp.md
"""

from __future__ import annotations

from sk8r.mcp.protocol import (
    ERR_INTERNAL,
    ERR_INVALID_PARAMS,
    ERR_INVALID_REQUEST,
    ERR_METHOD_NOT_FOUND,
    ERR_PARSE,
    JSONRPC_VERSION,
    LATEST_PROTOCOL_VERSION,
    MAX_MESSAGE_BYTES,
    STRUCTURED_CONTENT_MIN_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
    JsonRpcMessage,
    RpcError,
    ToolDefinition,
    ToolResult,
    negotiate_protocol_version,
    parse_jsonrpc_message,
)
from sk8r.mcp.registry import (
    READONLY_ANNOTATIONS,
    TOOL_NAMES,
    build_tool_definitions,
    dispatch_tool_call,
    tool_definition_to_dict,
)
from sk8r.mcp.server import SERVER_INSTRUCTIONS, SERVER_NAME, McpServer, serve_stdio

__all__ = [
    "ERR_INTERNAL",
    "ERR_INVALID_PARAMS",
    "ERR_INVALID_REQUEST",
    "ERR_METHOD_NOT_FOUND",
    "ERR_PARSE",
    "JSONRPC_VERSION",
    "LATEST_PROTOCOL_VERSION",
    "MAX_MESSAGE_BYTES",
    "READONLY_ANNOTATIONS",
    "SERVER_INSTRUCTIONS",
    "SERVER_NAME",
    "STRUCTURED_CONTENT_MIN_VERSION",
    "SUPPORTED_PROTOCOL_VERSIONS",
    "TOOL_NAMES",
    "JsonRpcMessage",
    "McpServer",
    "RpcError",
    "ToolDefinition",
    "ToolResult",
    "build_tool_definitions",
    "dispatch_tool_call",
    "negotiate_protocol_version",
    "parse_jsonrpc_message",
    "serve_stdio",
    "tool_definition_to_dict",
]
