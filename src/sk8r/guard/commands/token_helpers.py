"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re

_ANSI_CODE_RE = re.compile(r"([0-7]{1,3})|x([0-9A-Fa-f]{1,2})|[uU]([0-9A-Fa-f]{1,8})")
_MEMBER_RE = re.compile(r"(?:\.[A-Za-z_]\w*)+|(?=\[|\.['\"$(])")
_FOLDER_MEMBERS = frozenset({".path", ".providerpath"})
_ANSI_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'"}


def read_ansi_c_quoted(text: str, at: int) -> tuple[str, int]:
    parts: list[str] = []
    while at < len(text):
        ch = text[at]
        if ch == "'":
            return "".join(parts), at + 1
        if ch == "\\" and at + 1 < len(text):
            if code := _ANSI_CODE_RE.match(text, at + 1):
                digits, base = (code[1], 8) if code[1] else (code[2] or code[3], 16)
                parts.append(chr(min(int(digits, base), 0x10FFFF)))
                at = code.end()
                continue
            parts.append(_ANSI_ESCAPES.get(text[at + 1], text[at + 1]))
            at += 2
        else:
            parts.append(ch)
            at += 1
    return "".join(parts), at


def read_member(variable: str, text: str, at: int, *, unknown: str) -> tuple[str, int]:
    if not (match := _MEMBER_RE.match(text, at)):
        return variable, at
    if variable.strip(variable[:1]) == "pwd" and match[0].lower() in _FOLDER_MEMBERS:
        return variable, match.end()
    return unknown, match.end()


def scan_nested_in_body(body: str, *, powershell: bool) -> list[str]:
    esc = "`" if powershell else "\\"
    nested, idx = [], 0
    while idx < len(body):
        ch = body[idx]
        if ch == esc:
            idx += 2
        elif ch == "$" and body[idx + 1 : idx + 2] == "(":
            inner, idx = read_group(body, idx + 2, ")", opening="(", escape=esc, powershell=powershell)
            nested.append(inner)
        elif not powershell and ch == "`":
            inner, idx = read_group(body, idx + 1, "`", escape="\\", powershell=False)
            nested.append(inner)
        else:
            idx += 1
    return nested


def _skip_quoted_in_group(text: str, at: int, quote: str, *, escape: str, powershell: bool) -> int:
    at += 1
    while at < len(text):
        if text[at] == escape and quote == '"':
            at += 2
        elif text[at] == quote:
            if powershell and text[at + 1 : at + 2] == quote:
                at += 2
                continue
            return at + 1
        else:
            at += 1
    return at


def _read_heredoc_mark_in_group(text: str, at: int) -> tuple[tuple[str, bool] | None, int]:
    strip_tabs = text.startswith("<<-", at)
    at += 3 if strip_tabs else 2
    while at < len(text) and text[at] in " \t":
        at += 1
    chars: list[str] = []
    while at < len(text) and text[at] not in " \t\n);&|":
        if text[at] in "'\"":
            at += 1
        elif text[at] == "\\" and at + 1 < len(text):
            chars.append(text[at + 1])
            at += 2
        else:
            chars.append(text[at])
            at += 1
    return (("".join(chars), strip_tabs) if chars else None), at


def read_heredoc_body(
    text: str, at: int, mark: str, *, strip_tabs: bool, keep_lines: bool
) -> tuple[list[str], int]:
    lines: list[str] = []
    while at < len(text):
        end = text.find("\n", at)
        end = end if end >= 0 else len(text)
        line, at = text[at:end], end + 1
        if (line.lstrip("\t") if strip_tabs else line) == mark:
            break
        if keep_lines:
            lines.append(line)
    return lines, at


def read_group(
    text: str, at: int, close: str, *, opening: str = "", escape: str, powershell: bool
) -> tuple[str, int]:
    depth, start, docs, word_start = 1, at, [], True
    while at < len(text):
        char = text[at]
        if char == escape and close != escape:
            at, word_start = at + 2, False
            continue
        if not powershell and close == ")" and char == "#" and word_start:
            end = text.find("\n", at)
            at = end if end >= 0 else len(text)
            continue
        if (
            not powershell
            and close == ")"
            and text.startswith("<<", at)
            and not text.startswith("<<<", at)
        ):
            mark, at = _read_heredoc_mark_in_group(text, at)
            if mark is not None:
                docs.append(mark)
            word_start = True
            continue
        if char in "'\"" and close == ")":
            at = _skip_quoted_in_group(text, at, char, escape=escape, powershell=powershell)
            word_start = False
            continue
        at += 1
        if char == "\n":
            word_start = True
            for mark_text, strip_tabs in docs:
                _, at = read_heredoc_body(text, at, mark_text, strip_tabs=strip_tabs, keep_lines=False)
            docs.clear()
            continue
        word_start = char in " \t;|&("
        if opening and char == opening:
            depth += 1
        elif char == close:
            depth -= 1
            if not depth:
                return text[start : at - 1], at
    return text[start:], at
