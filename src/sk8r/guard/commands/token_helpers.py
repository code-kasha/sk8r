"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations


def scan_nested_in_body(body: str, *, powershell: bool) -> list[str]:
    nested: list[str] = []
    idx = 0
    while idx < len(body):
        ch = body[idx]
        if ch == ("`" if powershell else "\\"):
            idx += 2
            continue
        if ch == "$" and body[idx + 1 : idx + 2] == "(":
            idx += 2
            depth, start = 1, idx
            while idx < len(body) and depth > 0:
                if body[idx] == "(":
                    depth += 1
                elif body[idx] == ")":
                    depth -= 1
                idx += 1
            nested.append(body[start : idx - 1 if depth == 0 else idx])
            continue
        if not powershell and ch == "`":
            idx += 1
            start = idx
            while idx < len(body) and body[idx] != "`":
                idx += 2 if body[idx] == "\\" else 1
            nested.append(body[start:idx])
            idx += 1
            continue
        idx += 1
    return nested


def _skip_quoted_in_group(text: str, at: int, quote: str, *, escape: str, powershell: bool) -> int:
    at += 1
    while at < len(text):
        char = text[at]
        if char == escape and quote == '"':
            at += 2
            continue
        if char == quote:
            at += 2 if (powershell and text[at + 1 : at + 2] == quote) else 1
            if not (powershell and text[at - 1 : at] == quote and text[at - 2 : at - 1] == quote):
                return at
            continue
        at += 1
    return at


def _read_heredoc_mark_in_group(text: str, at: int) -> tuple[tuple[str, bool] | None, int]:
    strip_tabs = text.startswith("<<-", at)
    at += 3 if strip_tabs else 2
    while at < len(text) and text[at] in " \t":
        at += 1
    chars: list[str] = []
    while at < len(text) and text[at] not in " \t\n);&|":
        ch = text[at]
        if ch in "'\"":
            at += 1
        elif ch == "\\" and at + 1 < len(text):
            chars.append(text[at + 1])
            at += 2
        else:
            chars.append(ch)
            at += 1
    mark = "".join(chars)
    return ((mark, strip_tabs) if mark else None), at


def _skip_group_documents(text: str, at: int, docs: list[tuple[str, bool]]) -> int:
    for mark, strip_tabs in docs:
        while at < len(text):
            end = text.find("\n", at)
            end = end if end >= 0 else len(text)
            line, at = text[at:end], end + 1
            if (line.lstrip("\t") if strip_tabs else line) == mark:
                break
    docs.clear()
    return at


def read_group(
    text: str,
    at: int,
    close: str,
    *,
    opening: str = "",
    escape: str,
    powershell: bool,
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
        if not powershell and close == ")" and text.startswith("<<", at) and not text.startswith("<<<", at):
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
            if docs:
                at = _skip_group_documents(text, at, docs)
            continue
        word_start = char in " \t;|&("
        if opening and char == opening:
            depth += 1
        elif char == close:
            depth -= 1
            if not depth:
                return text[start : at - 1], at
    return text[start:], at
