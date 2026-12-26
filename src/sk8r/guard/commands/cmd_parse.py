"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re

from sk8r.guard.commands.tokens import (
    DEFAULT_SEP,
    MAX_TOKEN_CHARS,
    MAX_TOKENS,
    REQUIRED,
    UNKNOWN,
    VARIABLE,
    Token,
)

_CMD_OP_RE = re.compile(r"[0-9]?>>?(?:&[0-9])?|[0-9]?<[>&]?|&&|\|\||[&|()]")
_CMD_DUP_REDIR_RE = re.compile(r"&[0-9]$")
_CMD_SWITCH_RE = re.compile(r"^/(?:-?[A-Za-z]|a:[^/]*)$", re.IGNORECASE)
_CMD_ENV_RE = re.compile(r"%([A-Za-z_][A-Za-z0-9_():.~=-]*)%")
_CMD_DELAYED_RE = re.compile(r"![A-Za-z_][^!\n]*!")
_CMD_FOR_MOD_RE = re.compile(r"%~[dpnxfsatz$A-Za-z0-9:*]*", re.IGNORECASE)
_CMD_BUILTINS = frozenset({
    "del", "erase", "rd", "rmdir", "move", "ren", "rename",
    "cd", "chdir", "pushd", "popd", "cmd", "call", "set", "if", "for",
})
_CMD_STMT_SEPS = frozenset({"\n", "&&", "||", "|", "&", "(", ")"})
_CMD_CTRL_PREFIXES = frozenset({"do", "else"})
_CMD_PUNCT_SEP = frozenset(".+:[]")
_CMD_ESCAPED = frozenset('&|<>()^"')
_CMD_IF_UNARY = frozenset({"exist", "defined", "errorlevel", "cmdextversion"})
_CMD_IF_CMP = frozenset({"equ", "neq", "lss", "leq", "gtr", "geq"})


def _read_cmd_var(text: str, at: int) -> tuple[str, int]:
    if text[at] == "!":
        if match := _CMD_DELAYED_RE.match(text, at):
            return UNKNOWN, match.end()
        return "!", at + 1
    if match := _CMD_ENV_RE.match(text, at):
        name = match[1].strip().lower()
        if name == "cd":
            return f"{VARIABLE}pwd{VARIABLE}", match.end()
        if name in ("userprofile", "home"):
            return f"{VARIABLE}home{VARIABLE}", match.end()
        if name in ("temp", "tmp"):
            return f"{VARIABLE}env:{name}{VARIABLE}", match.end()
        return UNKNOWN, match.end()
    if text[at : at + 2] == "%%":
        nxt = text[at + 2 : at + 3]
        if nxt and (nxt.isalpha() or nxt == "~"):
            if nxt == "~" and (mod := _CMD_FOR_MOD_RE.match(text, at + 1)):
                return UNKNOWN, mod.end()
            return UNKNOWN, at + 3
        return "%", at + 2
    if text[at : at + 2] == "%~":
        if mod := _CMD_FOR_MOD_RE.match(text, at):
            return UNKNOWN, mod.end()
        return UNKNOWN, at + 2
    nxt = text[at + 1 : at + 2]
    if nxt and (nxt.isalpha() or nxt in "0123456789*"):
        return UNKNOWN, at + 2
    return "%", at + 1


def _in_cmd_builtin_stmt(tokens: list[Token], parts: list[str] | None) -> bool:
    idx = len(tokens)
    while idx > 0 and not (tokens[idx - 1].operator and tokens[idx - 1].text in _CMD_STMT_SEPS):
        idx -= 1
    while idx < len(tokens):
        tok = tokens[idx]
        if tok.operator:
            idx += 1
            if not _CMD_DUP_REDIR_RE.search(tok.text):
                if idx < len(tokens) and not tokens[idx].operator:
                    idx += 1
                elif idx == len(tokens):
                    return True
            continue
        if not tok.quoted and tok.text.lower() in _CMD_CTRL_PREFIXES:
            idx += 1
            continue
        return tok.text.lower() in _CMD_BUILTINS
    if parts is None:
        return True
    return "".join(parts).lower() in (_CMD_BUILTINS | _CMD_CTRL_PREFIXES)


def tokenize_cmd(text: str) -> list[Token]:
    cleaned = text.replace(UNKNOWN, "").replace(VARIABLE, "").replace(DEFAULT_SEP, "").replace(REQUIRED, "")
    src = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    tokens: list[Token] = []
    parts: list[str] | None = None
    word_len, quoted, in_quote, at = 0, False, False, 0

    def add(piece: str, *, is_quoted: bool = False) -> None:
        nonlocal parts, word_len, quoted
        if parts is None:
            parts = []
        parts.append(piece)
        word_len += len(piece)
        if word_len > MAX_TOKEN_CHARS:
            raise ValueError("command token is too long")
        quoted |= is_quoted

    def finish() -> None:
        nonlocal parts, word_len, quoted
        if parts is not None:
            tokens.append(Token("".join(parts), quoted=quoted))
            parts, word_len, quoted = None, 0, False

    while at < len(src):
        ch = src[at]
        if ch in "%!":
            val, at = _read_cmd_var(src, at)
            add(val, is_quoted=in_quote)
            continue
        if ch == '"':
            if not in_quote and parts is not None and "".join(parts).startswith("/"):
                finish()
            in_quote = not in_quote
            quoted = True
            at += 1
            continue
        if in_quote:
            add(ch, is_quoted=True)
            at += 1
            continue
        if ch == "^":
            at += 1
            if at < len(src) and src[at] == "\n":
                at += 1
            in_redir_target = (
                bool(tokens)
                and tokens[-1].operator
                and tokens[-1].text not in _CMD_STMT_SEPS
                and not _CMD_DUP_REDIR_RE.search(tokens[-1].text)
            )
            if at < len(src) and (src[at] in _CMD_ESCAPED or (in_redir_target and src[at] in " \t,;=")):
                add(src[at])
                at += 1
            continue
        if ch == "@" and parts is None:
            at += 1
            continue
        if ch == "\n":
            finish()
            tokens.append(Token("\n", operator=True))
            at += 1
        elif ch in " \t":
            finish()
            at += 1
        elif ch in ",;=":
            if _in_cmd_builtin_stmt(tokens, parts):
                finish()
            else:
                add(ch)
            at += 1
        elif match := _CMD_OP_RE.match(src, at):
            if parts is not None and match[0][0].isdigit():
                add(ch)
                at += 1
            else:
                finish()
                tokens.append(Token(match[0], operator=True))
                at = match.end()
        elif ch == "/" and parts is not None and (
            (cur := "".join(parts)).lower() in _CMD_BUILTINS or cur.startswith("/")
        ):
            finish()
            add("/")
            at += 1
        elif (
            ch in _CMD_PUNCT_SEP
            and parts is not None
            and "".join(parts).lower() in _CMD_BUILTINS
            and not (ch == "." and src[at : at + 4].lower() == ".exe")
        ):
            finish()
            at += 1
        else:
            add(ch)
            at += 1
        if len(tokens) > MAX_TOKENS:
            raise ValueError("command has too many tokens")
    finish()
    return tokens


def is_cmd_switch(arg: str) -> bool:
    return bool(_CMD_SWITCH_RE.match(arg))


def strip_cmd_control(tokens: list[Token]) -> list[Token]:
    idx = 0
    while idx < len(tokens) and not tokens[idx].operator:
        low = tokens[idx].text.lower()
        if low in ("else", "do"):
            idx += 1
            continue
        if low == "for":
            do_idx = next((i for i in range(idx + 1, len(tokens)) if not tokens[i].operator and tokens[i].text.lower() == "do"), -1)
            return tokens[do_idx + 1 :] if do_idx >= 0 else []
        if low == "if":
            idx += 1
            if idx < len(tokens) and not tokens[idx].operator and tokens[idx].text.lower() == "/i":
                idx += 1
            if idx < len(tokens) and not tokens[idx].operator and tokens[idx].text.lower() == "not":
                idx += 1
            if idx < len(tokens) and not tokens[idx].operator and tokens[idx].text.lower() in _CMD_IF_UNARY:
                idx += 2
            elif idx + 2 < len(tokens) and not tokens[idx + 1].operator and tokens[idx + 1].text.lower() in _CMD_IF_CMP:
                idx += 3
            else:
                idx += 2
            continue
        break
    return tokens[idx:]
