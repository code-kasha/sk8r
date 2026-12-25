"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re

PS_SINGLE_QUOTES = "'\u2018\u2019\u201a\u201b"
PS_DOUBLE_QUOTES = '"\u201c\u201d\u201e'
PS_DASHES = "-\u2013\u2014\u2015"
PS_WHITESPACE = frozenset(
    "\x00\t\x0b\x0c \x85\xa0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000"
)

_ANSI_CODE_RE = re.compile(r"([0-7]{1,3})|x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})")
_PS_UNICODE_RE = re.compile(r"u\{([0-9A-Fa-f]{1,6})\}")
_PS_ESCAPES = {"0": "\x00", "a": "\a", "b": "\b", "e": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}
_MEMBER_RE = re.compile(r"(?:\.[A-Za-z_]\w*)+|(?=\[|\.['\"$(])")
_FOLDER_MEMBERS = frozenset({".path", ".providerpath"})
_ANSI_ESCAPES = {
    "a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f",
    "n": "\n", "r": "\r", "t": "\t", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?",
}
_PS_HERE_SQ_END = re.compile(r"\n['\u2018\u2019\u201a\u201b]@")
_PS_HERE_DQ_END = re.compile(r'\n["\u201c\u201d\u201e]@')


def norm_ps_dash(text: str) -> str:
    idx = 0
    while idx < len(text) and text[idx] in PS_DASHES:
        idx += 1
    return ("-" * idx + text[idx:]) if idx else text


def read_ps_escape(text: str, at: int) -> tuple[str, int]:
    if at >= len(text):
        return "", at
    ch = text[at]
    if ch == "\n":
        return "", at + 1
    if match := _PS_UNICODE_RE.match(text, at):
        code = int(match[1], 16)
        if code <= 0x10FFFF:
            return chr(code), match.end()
    return _PS_ESCAPES.get(ch, ch), at + 1


def read_single_quoted(text: str, at: int, *, powershell: bool) -> tuple[str, int]:
    if not powershell:
        end = text.find("'", at)
        end = end if end >= 0 else len(text)
        return text[at:end], end + 1
    parts: list[str] = []
    while True:
        start = at
        while at < len(text) and text[at] not in PS_SINGLE_QUOTES:
            at += 1
        parts.append(text[start:at])
        at += 1
        if at < len(text) and text[at] in PS_SINGLE_QUOTES:
            parts.append(text[at])
            at += 1
            continue
        return "".join(parts), at


def find_ps_herestring_end(text: str, at: int, *, double: bool) -> int:
    pattern = _PS_HERE_DQ_END if double else _PS_HERE_SQ_END
    match = pattern.search(text, at)
    return match.start() if match else -1


def read_ansi_c_quoted(text: str, at: int) -> tuple[str, int]:
    parts: list[str] = []
    while at < len(text):
        ch = text[at]
        if ch == "'":
            return "".join(parts), at + 1
        if ch == "\\" and at + 1 < len(text):
            if code := _ANSI_CODE_RE.match(text, at + 1):
                digits, base = (code[1], 8) if code[1] else (code[2] or code[3] or code[4], 16)
                parts.append(chr(min(int(digits, base), 0x10FFFF)))
                at = code.end()
                continue
            if text[at + 1] == "c" and at + 2 < len(text):
                ctrl = text[at + 2]
                parts.append("\x7f" if ctrl == "?" else chr(ord(ctrl.upper()) ^ 0x40))
                at += 3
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
    is_double = quote in (PS_DOUBLE_QUOTES if powershell else '"')
    closers = (PS_DOUBLE_QUOTES if is_double else PS_SINGLE_QUOTES) if powershell else quote
    at += 1
    while at < len(text):
        if text[at] == escape and is_double:
            at += 2
        elif text[at] in closers:
            if powershell and text[at + 1 : at + 2] in closers:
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
    quotes = (PS_SINGLE_QUOTES + PS_DOUBLE_QUOTES) if powershell else "'\""
    while at < len(text):
        char = text[at]
        if char == escape and close != escape:
            at, word_start = at + 2, False
            continue
        if powershell and text.startswith("<#", at):
            end = text.find("#>", at + 2)
            at, word_start = (end + 2 if end >= 0 else len(text)), True
            continue
        if close == ")" and char == "#" and word_start:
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
        if not powershell and close == ")" and char == "$" and text[at + 1 : at + 2] == "'":
            _, at = read_ansi_c_quoted(text, at + 2)
            word_start = False
            continue
        if char in quotes and close == ")":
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
        word_start = (char in PS_WHITESPACE if powershell else char in " \t") or char in ";&|("
        if opening and char == opening:
            depth += 1
        elif char == close:
            depth -= 1
            if not depth:
                return text[start : at - 1], at
    return text[start:], at
