"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra
Date: 2026-12-26
Docs: src/sk8r/docs/code/mcp.md
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sk8r.core.records.models import sanitize_display_text

JSONRPC_VERSION = "2.0"
LATEST_PROTOCOL_VERSION = "2025-11-25"
SUPPORTED_PROTOCOL_VERSIONS = (
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
STRUCTURED_CONTENT_MIN_VERSION = "2025-06-18"
MAX_MESSAGE_BYTES = 1_048_576

ERR_PARSE = -32700
ERR_INVALID_REQUEST = -32600
ERR_METHOD_NOT_FOUND = -32601
ERR_INVALID_PARAMS = -32602
ERR_INTERNAL = -32603


class RpcError(Exception):
    def __init__(
        self,
        code: int,
        message: str,
        *,
        request_id: str | int | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.request_id = request_id
        self.data = data


@dataclass(frozen=True)
class JsonRpcMessage:
    request_id: str | int | None
    has_id: bool
    method: str
    params: dict[str, Any] | None


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    title: str
    description: str
    input_schema: dict[str, Any]
    annotations: dict[str, Any]


@dataclass(frozen=True)
class ToolResult:
    payload: dict[str, Any] | None = None
    text: str | None = None
    is_error: bool = False


def is_valid_request_id(value: Any) -> bool:
    return isinstance(value, str) or (isinstance(value, int) and not isinstance(value, bool))


def negotiate_protocol_version(requested: str) -> str:
    if requested in SUPPORTED_PROTOCOL_VERSIONS:
        return requested
    return LATEST_PROTOCOL_VERSION


def supports_structured_content(protocol_version: str | None) -> bool:
    if not protocol_version:
        return False
    return protocol_version >= STRUCTURED_CONTENT_MIN_VERSION


def _reject_json_constant(token: str) -> Any:
    raise RpcError(ERR_PARSE, f"Parse error: unsupported JSON constant {token!r}.")


def parse_jsonrpc_message(raw_line: str) -> JsonRpcMessage | None:
    if not raw_line.strip():
        return None
    try:
        parsed = json.loads(raw_line, parse_constant=_reject_json_constant)
    except (ValueError, RecursionError) as exc:
        raise RpcError(ERR_PARSE, "Parse error: invalid JSON.") from exc

    if not isinstance(parsed, dict):
        raise RpcError(ERR_INVALID_REQUEST, "Invalid Request: message must be a JSON object.")

    has_id = "id" in parsed
    request_id: str | int | None = None
    if has_id:
        raw_id = parsed["id"]
        if not is_valid_request_id(raw_id):
            raise RpcError(
                ERR_INVALID_REQUEST,
                "Invalid Request: `id` must be a non-null string or integer.",
            )
        request_id = raw_id

    if parsed.get("jsonrpc") != JSONRPC_VERSION:
        raise RpcError(
            ERR_INVALID_REQUEST,
            'Invalid Request: `jsonrpc` must be "2.0".',
            request_id=request_id,
        )

    method = parsed.get("method")
    if not isinstance(method, str) or not method.strip():
        raise RpcError(
            ERR_INVALID_REQUEST,
            "Invalid Request: `method` must be a non-empty string.",
            request_id=request_id,
        )

    raw_params = parsed.get("params")
    if raw_params is not None and not isinstance(raw_params, dict):
        if not has_id:
            return JsonRpcMessage(request_id=None, has_id=False, method=method, params=None)
        raise RpcError(
            ERR_INVALID_PARAMS,
            "Invalid params: `params` must be an object.",
            request_id=request_id,
        )

    return JsonRpcMessage(
        request_id=request_id,
        has_id=has_id,
        method=method,
        params=raw_params,
    )


def build_result_response(request_id: str | int, result: dict[str, Any]) -> dict[str, Any]:
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": request_id,
        "result": result,
    }


def build_error_response(
    request_id: str | int | None,
    code: int,
    message: str,
    *,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    error_obj: dict[str, Any] = {
        "code": code,
        "message": sanitize_display_text(message),
    }
    if data is not None:
        error_obj["data"] = data
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": request_id,
        "error": error_obj,
    }


def encode_jsonrpc_message(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def require_object(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise RpcError(ERR_INVALID_PARAMS, f"Invalid params: `{name}` must be an object.")
    return value


def reject_unknown_keys(
    mapping: dict[str, Any],
    allowed: frozenset[str],
    context: str,
) -> None:
    unknown = sorted(key for key in mapping if key not in allowed)
    if unknown:
        joined = ", ".join(unknown[:5])
        raise RpcError(ERR_INVALID_PARAMS, f"Invalid params for `{context}`: unexpected field(s) {joined}.")


def read_opt_int(
    mapping: dict[str, Any],
    key: str,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    if key not in mapping or mapping[key] is None:
        return default
    value = mapping[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise RpcError(ERR_INVALID_PARAMS, f"Invalid params: `{key}` must be an integer.")
    if value < minimum or value > maximum:
        raise RpcError(
            ERR_INVALID_PARAMS,
            f"Invalid params: `{key}` must be between {minimum} and {maximum}.",
        )
    return value


def read_opt_bool(
    mapping: dict[str, Any],
    key: str,
    *,
    default: bool,
) -> bool:
    if key not in mapping or mapping[key] is None:
        return default
    value = mapping[key]
    if not isinstance(value, bool):
        raise RpcError(ERR_INVALID_PARAMS, f"Invalid params: `{key}` must be a boolean.")
    return value


def read_opt_str(
    mapping: dict[str, Any],
    key: str,
    *,
    max_chars: int,
    allow_blank: bool = False,
) -> str | None:
    if key not in mapping or mapping[key] is None:
        return None
    value = mapping[key]
    if not isinstance(value, str):
        raise RpcError(ERR_INVALID_PARAMS, f"Invalid params: `{key}` must be a string.")
    cleaned = sanitize_display_text(value).strip()
    if not allow_blank and not cleaned:
        raise RpcError(ERR_INVALID_PARAMS, f"Invalid params: `{key}` must not be blank.")
    if len(cleaned) > max_chars:
        raise RpcError(
            ERR_INVALID_PARAMS,
            f"Invalid params: `{key}` must be at most {max_chars} characters.",
        )
    return cleaned


def read_opt_enum(
    mapping: dict[str, Any],
    key: str,
    *,
    choices: frozenset[str],
    default: str,
) -> str:
    if key not in mapping or mapping[key] is None:
        return default
    value = mapping[key]
    if not isinstance(value, str) or value not in choices:
        expected = ", ".join(sorted(choices))
        raise RpcError(
            ERR_INVALID_PARAMS,
            f"Invalid params: `{key}` must be one of: {expected}.",
        )
    return value
