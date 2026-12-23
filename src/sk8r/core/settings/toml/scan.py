"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/settings.md
"""

from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class TomlAssignment:
    line_idx: int
    val_start: int
    val_end: int
    is_multiline: bool
    is_inline_table: bool
    ambiguous: bool = False


def line_eol_split(line: str) -> tuple[str, str]:
    if line.endswith("\r\n"):
        return line[:-2], "\r\n"
    if line.endswith(("\n", "\r")):
        return line[:-1], line[-1]
    return line, ""


def parse_toml_key_path(raw: str) -> tuple[str, ...] | None:
    parts: list[str] = []
    idx, length = 0, len(raw)
    while idx < length:
        while idx < length and raw[idx] in (" ", "\t"):
            idx += 1
        if idx >= length:
            return None
        ch = raw[idx]
        if ch == '"':
            idx += 1
            buf: list[str] = []
            closed = False
            while idx < length:
                c = raw[idx]
                if c == "\\" and idx + 1 < length:
                    buf.extend((c, raw[idx + 1]))
                    idx += 2
                    continue
                if c == '"':
                    idx += 1
                    closed = True
                    break
                buf.append(c)
                idx += 1
            if not closed:
                return None
            try:
                parts.append(str(json.loads('"' + "".join(buf) + '"')))
            except json.JSONDecodeError:
                return None
        elif ch == "'":
            end = raw.find("'", idx + 1)
            if end == -1:
                return None
            parts.append(raw[idx + 1 : end])
            idx = end + 1
        else:
            start = idx
            while idx < length and (raw[idx].isalnum() or raw[idx] in ("_", "-")):
                idx += 1
            if idx == start:
                return None
            parts.append(raw[start:idx])
        while idx < length and raw[idx] in (" ", "\t"):
            idx += 1
        if idx < length:
            if raw[idx] != ".":
                return None
            idx += 1
            if idx >= length:
                return None
    return tuple(parts) if parts else None


def find_key_eq(body: str) -> tuple[tuple[str, ...], int] | None:
    idx, length = 0, len(body)
    in_quote: str | None = None
    while idx < length:
        ch = body[idx]
        if in_quote == '"':
            if ch == "\\" and idx + 1 < length:
                idx += 2
                continue
            if ch == '"':
                in_quote = None
        elif in_quote == "'":
            if ch == "'":
                in_quote = None
        elif ch in ('"', "'"):
            in_quote = ch
        elif ch == "#":
            return None
        elif ch == "=":
            key_path = parse_toml_key_path(body[:idx].strip())
            return (key_path, idx) if key_path is not None else None
        idx += 1
    return None


def scan_toml_segment(
    body: str,
    start_idx: int,
    ml_quote: str | None,
    bracket_depth: int,
) -> tuple[str | None, int, int | None]:
    idx, length = start_idx, len(body)
    comment_idx: int | None = None
    in_quote: str | None = None
    while idx < length:
        if ml_quote == '"""':
            if body[idx] == "\\" and idx + 1 < length:
                idx += 2
                continue
            if body.startswith('"""', idx):
                idx += 3
                extra = 0
                while idx < length and body[idx] == '"' and extra < 2:
                    idx += 1
                    extra += 1
                ml_quote = None
                continue
            idx += 1
            continue
        if ml_quote == "'''":
            if body.startswith("'''", idx):
                idx += 3
                extra = 0
                while idx < length and body[idx] == "'" and extra < 2:
                    idx += 1
                    extra += 1
                ml_quote = None
                continue
            idx += 1
            continue
        ch = body[idx]
        if in_quote == '"':
            if ch == "\\" and idx + 1 < length:
                idx += 2
                continue
            if ch == '"':
                in_quote = None
        elif in_quote == "'":
            if ch == "'":
                in_quote = None
        elif body.startswith('"""', idx):
            ml_quote = '"""'
            idx += 3
            continue
        elif body.startswith("'''", idx):
            ml_quote = "'''"
            idx += 3
            continue
        elif ch in ('"', "'"):
            in_quote = ch
        elif ch == "#":
            if bracket_depth == 0:
                comment_idx = idx
            break
        elif ch in ("[", "{"):
            bracket_depth += 1
        elif ch in ("]", "}"):
            bracket_depth = max(0, bracket_depth - 1)
        idx += 1
    return ml_quote, bracket_depth, comment_idx


def parse_table_header(body: str) -> tuple[bool, tuple[str, ...] | None] | None:
    stripped = body.lstrip(" \t")
    if not stripped.startswith("["):
        return None
    is_array = stripped.startswith("[[")
    idx = 2 if is_array else 1
    in_quote: str | None = None
    close_pos: int | None = None
    while idx < len(stripped):
        ch = stripped[idx]
        if in_quote == '"':
            if ch == "\\" and idx + 1 < len(stripped):
                idx += 2
                continue
            if ch == '"':
                in_quote = None
        elif in_quote == "'":
            if ch == "'":
                in_quote = None
        elif ch in ('"', "'"):
            in_quote = ch
        elif (is_array and stripped.startswith("]]", idx)) or (not is_array and ch == "]"):
            close_pos = idx
            break
        idx += 1
    if close_pos is None:
        return None
    inner = stripped[(2 if is_array else 1) : close_pos].strip()
    rest = stripped[close_pos + (2 if is_array else 1) :].lstrip(" \t")
    if rest and not rest.startswith("#"):
        return None
    return (True, None) if is_array else (False, parse_toml_key_path(inner))
