"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), GPT-6.3 Astra, Claude Opus 5.6, GPT-6.2 Sol, Claude Sonnet 5.6, DeepSeek V4.1 Flash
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
_CMD_ATTACHED_SWITCH_RE = re.compile(
    r"/(?:-?[A-Za-z]|a:[^/\s,;=&|<>()\"]*)(?=$|[/\s,;=&|<>()\"])", re.IGNORECASE
)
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


def tokenize_cmd(text: str) -> list[Token]:
    cleaned = text.replace(UNKNOWN, "").replace(VARIABLE, "").replace(DEFAULT_SEP, "").replace(REQUIRED, "")
    src = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    tokens: list[Token] = []
    parts: list[str] | None = None
    word_len, quoted, in_quote, at = 0, False, False, 0
    stmt_builtin: bool | None = None
    expect_redir_target = False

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
        nonlocal parts, word_len, quoted, stmt_builtin, expect_redir_target
        if parts is not None:
            tok = Token("".join(parts), quoted=quoted)
            tokens.append(tok)
            if expect_redir_target:
                expect_redir_target = False
            elif stmt_builtin is None and (tok.quoted or tok.text.lower() not in _CMD_CTRL_PREFIXES):
                stmt_builtin = tok.text.lower() in _CMD_BUILTINS
            parts, word_len, quoted = None, 0, False

    def push_op(op: str) -> None:
        nonlocal stmt_builtin, expect_redir_target
        finish()
        tokens.append(Token(op, operator=True))
        if op in _CMD_STMT_SEPS:
            stmt_builtin, expect_redir_target = None, False
        else:
            expect_redir_target = not bool(_CMD_DUP_REDIR_RE.search(op))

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
            if at < len(src) and (
                src[at] in _CMD_ESCAPED
                or (expect_redir_target and (src[at] in ",;=" or (src[at] != "\n" and src[at].isspace())))
            ):
                add(src[at])
                at += 1
            continue
        if ch == "@" and parts is None:
            at += 1
            continue
        if ch == "\n":
            push_op("\n")
            at += 1
        elif ch.isspace():
            finish()
            at += 1
        elif ch in ",;=":
            should_split = (
                stmt_builtin
                if stmt_builtin is not None
                else (
                    expect_redir_target
                    or parts is None
                    or "".join(parts).lower() in (_CMD_BUILTINS | _CMD_CTRL_PREFIXES)
                )
            )
            if should_split:
                finish()
            else:
                add(ch)
            at += 1
        elif match := _CMD_OP_RE.match(src, at):
            if parts is not None and match[0][0].isdigit():
                add(ch)
                at += 1
            else:
                push_op(match[0])
                at = match.end()
        elif ch == "/" and parts is not None and (
            (cur := "".join(parts)).lower() in _CMD_BUILTINS
            or cur.startswith("/")
            or (stmt_builtin and not expect_redir_target and _CMD_ATTACHED_SWITCH_RE.match(src, at))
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
