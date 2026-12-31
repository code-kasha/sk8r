"""
Written by: Claude Opus 5.6, Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-31
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sk8r.guard.commands import token_helpers as th

UNKNOWN = "\x00"
VARIABLE = "\x01"
DEFAULT_SEP = "\x02"
REQUIRED = "\x03"
MAX_TOKENS = 4_000
MAX_TOKEN_CHARS = 16_384

_BASH_OPERATOR = re.compile(r"[0-9]{0,4}[&]?>>?[|&]?|<<<|<<-?|[0-9]{0,4}<[>&]?|&&|\|\|?&?|;;?&?|[&()]")
_PS_OPERATOR = re.compile(r"[0-9*]?>>?(?:&[0-9])?|&&|\|\|?|[;&{}(),]")
_NAME = re.compile(r"\{([A-Za-z_][\w:]*)\}|((?:[A-Za-z]+:)?[A-Za-z_]\w*)")
_BRACE_DEFAULT = re.compile(r"\{([A-Za-z_]\w*):?-([^{}$`\\]*)\}")
_BRACE_REQUIRED = re.compile(r"\{([A-Za-z_]\w*):\?[^{}$`\\]*\}")
_BRACE_ASSIGN = re.compile(r"\{([A-Za-z_]\w*):?=[^}]*\}")
_PS_SCOPE = re.compile(r"^(?:global|script|local|private|variable):")
_PS_TYPE_CAST = re.compile(r"\[[A-Za-z_][\w.\[\],]*\]")
_STARTS_VALUE = (":", "=", "+", "!", "]", ",")
_PS_STATUS = re.compile(r"[ \t]*(!?)\$\?[ \t]*(?=\))")


@dataclass(frozen=True)
class Token:
    text: str
    operator: bool = False
    nested: tuple[str, ...] = ()
    quoted: bool = False
    has_brace: bool = False
    unquoted_var: bool = False
    ps_status: bool = False


class _TokenReader:
    def __init__(self, text: str, *, powershell: bool) -> None:
        cleaned = text.replace(UNKNOWN, " " if powershell else "").replace(VARIABLE, "").replace(DEFAULT_SEP, "").replace(REQUIRED, "")
        self.text = cleaned.replace("\r\n", "\n").replace("\r", "\n") if powershell else cleaned.replace("\r\n", "\n")
        self.powershell = powershell
        self.escape = "`" if powershell else "\\"
        self.at = self.word_len = 0
        self.word_parts: list[str] | None = None
        self.word_quoted = self.word_has_brace = self.word_unquoted_var = False
        self.nested: list[str] = []
        self.tokens: list[Token] = []
        self.documents: list[tuple[str, bool, bool]] = []
        self.document_mark: bool | None = None

    def _add(self, text: str, *, quoted: bool = False, brace: bool = False, unquoted_var: bool = False) -> None:
        if self.word_parts is None:
            self.word_parts = []
        self.word_parts.append(text)
        self.word_len += len(text)
        if self.word_len > MAX_TOKEN_CHARS:
            raise ValueError("command token is too long")
        self.word_quoted |= quoted
        self.word_has_brace |= brace
        self.word_unquoted_var |= unquoted_var

    def _finish(self) -> None:
        if self.word_parts is None:
            return
        word = "".join(self.word_parts)
        if self.document_mark is not None:
            self.documents.append((word, self.document_mark, self.word_quoted))
            self.document_mark = None
        else:
            self.tokens.append(Token(
                word, nested=tuple(self.nested), quoted=self.word_quoted,
                has_brace=self.word_has_brace, unquoted_var=self.word_unquoted_var,
            ))
        self.word_parts, self.word_len, self.nested = None, 0, []
        self.word_quoted = self.word_has_brace = self.word_unquoted_var = False

    def _group(self, close: str, opening: str = "") -> str:
        body, self.at = th.read_group(self.text, self.at, close, opening=opening, escape=self.escape, powershell=self.powershell)
        return body

    def _arithmetic(self, at: int) -> str | None:
        if self.text[at - 1 : at] != "(":
            return None
        start, self.at = self.at, at
        body = self._group(")", "(")
        if self.text[self.at : self.at + 1] == ")":
            self.at += 1
            return body
        self.at = start
        return None

    def _dollar(self) -> str:
        self.at += 1
        following = self.text[self.at : self.at + 1]
        if following == "(":
            self.at += 1
            if not self.powershell and (body := self._arithmetic(self.at + 1)) is not None:
                self.nested.extend(th.scan_nested_in_body(body, powershell=False))
                return UNKNOWN
            self.nested.append(self._group(")", "("))
            return UNKNOWN
        if not self.powershell and following == "'":
            val, self.at = th.read_ansi_c_quoted(self.text, self.at + 1)
            return val
        if not self.powershell and following == '"':
            self.at += 1
            return self._double_quoted()
        if not self.powershell and (m := _BRACE_DEFAULT.match(self.text, self.at)):
            self.at = m.end()
            return f"{VARIABLE}{m[1]}{DEFAULT_SEP}{m[2]}{VARIABLE}"
        if not self.powershell and (m := _BRACE_REQUIRED.match(self.text, self.at)):
            self.at = m.end()
            return f"{VARIABLE}{m[1]}{DEFAULT_SEP}{REQUIRED}{VARIABLE}"
        if not self.powershell and (m := _BRACE_ASSIGN.match(self.text, self.at)):
            self.at = m.end()
            return f"{VARIABLE}{m[1]}{DEFAULT_SEP}{UNKNOWN}{VARIABLE}"
        if match := _NAME.match(self.text, self.at):
            self.at, name = match.end(), match[1] or match[2]
            if not self.powershell and ":" in name:
                if match[1]:
                    return UNKNOWN
                self.at -= len(name) - name.index(":")
                name = name[: name.index(":")]
            name = _PS_SCOPE.sub("", name.lower()) if self.powershell else name
            return f"{VARIABLE}{name}{VARIABLE}"
        if following == "{":
            self.at += 1
            self._group("}", "{")
            return UNKNOWN
        if following and following in "?!#@*$0123456789-^_":
            self.at += 1
            return UNKNOWN
        return "$"

    def _double_quoted(self) -> str:
        parts: list[str] = []
        closers = th.PS_DOUBLE_QUOTES if self.powershell else '"'
        while self.at < len(self.text):
            char, following = self.text[self.at], self.text[self.at + 1 : self.at + 2]
            if char in closers and not (self.powershell and following and following in closers):
                self.at += 1
                break
            if char in closers:
                parts.append(following)
                self.at += 2
            elif char == self.escape and self.powershell:
                val, self.at = th.read_ps_escape(self.text, self.at + 1)
                parts.append(val)
            elif char == self.escape and following in '$`"\\\n':
                parts.append(following.strip("\n"))
                self.at += 2
            elif char == "$":
                parts.append(self._dollar())
            elif char == "`" and not self.powershell:
                parts.append(self._backquoted())
            else:
                parts.append(char)
                self.at += 1
        return "".join(parts)

    def _backquoted(self) -> str:
        self.at += 1
        self.nested.append(self._group("`"))
        return UNKNOWN

    def _skip_documents(self) -> None:
        for mark, strip_tabs, quoted_mark in self.documents:
            lines, self.at = th.read_heredoc_body(
                self.text, self.at, mark, strip_tabs=strip_tabs, keep_lines=not quoted_mark
            )
            if lines and (found := th.scan_nested_in_body("\n".join(lines), powershell=False)):
                self.tokens.append(Token("", nested=tuple(found)))
        self.documents.clear()

    def _operator(self, operator: str) -> None:
        self._finish()
        if not self.powershell and operator in ("<<", "<<-"):
            self.document_mark = operator == "<<-"
            operator = "<<"
        self.tokens.append(Token(operator, operator=True))
        if self.powershell and operator == "(" and (status := _PS_STATUS.match(self.text, self.at)):
            self.tokens.append(Token(status[1] + UNKNOWN, ps_status=True))
            self.at = status.end()

    def _powershell_part(self) -> bool:
        text, char = self.text, self.text[self.at]
        following = text[self.at + 1 : self.at + 2]
        if self.word_parts is None and char == "@" and following and following in (th.PS_SINGLE_QUOTES + th.PS_DOUBLE_QUOTES):
            is_double = following in th.PS_DOUBLE_QUOTES
            end = th.find_ps_herestring_end(text, self.at + 2, double=is_double)
            body = text[self.at + 2 : end if end >= 0 else len(text)].lstrip("\n")
            if is_double:
                self.nested.extend(th.scan_nested_in_body(body, powershell=True))
            self._add(UNKNOWN if is_double else body, quoted=True)
            self.at = end + 3 if end >= 0 else len(text)
        elif text.startswith("<#", self.at):
            self._finish()
            end = text.find("#>", self.at + 2)
            self.at = end + 2 if end >= 0 else len(text)
        elif char == "@" and following == "(":
            self.at += 2
            self._operator("@(")
        elif char == "[" and (self.word_parts is None or self.word_parts[-1].endswith("=")) and (
            cast := _PS_TYPE_CAST.match(text, self.at)
        ):
            self.at = cast.end()
        else:
            return False
        return True

    def _step(self) -> None:
        char = self.text[self.at]
        pattern = _PS_OPERATOR if self.powershell else _BASH_OPERATOR
        if self.powershell and self._powershell_part():
            return
        if (
            not self.powershell and self.word_parts is None and self.text.startswith("((", self.at)
            and (body := self._arithmetic(self.at + 2)) is not None
        ):
            if found := th.scan_nested_in_body(body, powershell=False):
                self.tokens.append(Token("", nested=tuple(found)))
            return
        if not self.powershell and char in "!@+?*" and self.text[self.at + 1 : self.at + 2] == "(":
            self.at += 2
            self._group(")", "(")
            self._add(UNKNOWN)
            return
        if char == self.escape:
            if self.powershell:
                val, self.at = th.read_ps_escape(self.text, self.at + 1)
                if val:
                    self._add(val, quoted=self.document_mark is not None)
            else:
                following = self.text[self.at + 1 : self.at + 2]
                if following != "\n":
                    self._add(following, quoted=self.document_mark is not None)
                self.at += 2
        elif char in (th.PS_SINGLE_QUOTES if self.powershell else "'"):
            found, self.at = th.read_single_quoted(self.text, self.at + 1, powershell=self.powershell)
            self._add(found, quoted=True)
        elif char in (th.PS_DOUBLE_QUOTES if self.powershell else '"'):
            self.at += 1
            self._add(self._double_quoted(), quoted=True)
        elif char == "$":
            quoted = not self.powershell and self.text[self.at + 1 : self.at + 2] in "'\""
            val = self._dollar()
            starts_word = self.word_parts is None or self.word_parts[-1].endswith(_STARTS_VALUE)
            if self.powershell and starts_word and val.startswith(VARIABLE):
                unknown = f"{val[:-1]}{DEFAULT_SEP}{UNKNOWN}{VARIABLE}"
                val, self.at = th.read_member(val, self.text, self.at, unknown=unknown)
            self._add(val, quoted=quoted, unquoted_var=(not self.powershell and VARIABLE in val))
        elif char == "`" and not self.powershell:
            self._add(self._backquoted())
        elif char == "#" and self.word_parts is None:
            end = self.text.find("\n", self.at)
            self.at = end if end >= 0 else len(self.text)
        elif char == "\n" or (char in th.PS_WHITESPACE if self.powershell else char in " \t\r"):
            self._finish()
            self.at += 1
            if char == "\n":
                self.tokens.append(Token("\n", operator=True))
                self._skip_documents()
        elif (match := pattern.match(self.text, self.at)) and not (
            self.word_parts is not None and match[0][0].isdigit()
        ):
            self.at = match.end()
            self._operator(match[0])
        elif (
            not self.powershell
            and char in "{}"
            and self.word_parts is None
            and self.text[self.at + 1 : self.at + 2] in (" ", "\t", "\n", ";", "")
        ):
            self.at += 1
            self._operator(char)
        else:
            self._add(char, brace=(not self.powershell and char == "{"))
            self.at += 1

    def read(self) -> list[Token]:
        while self.at < len(self.text):
            self._step()
            if len(self.tokens) > MAX_TOKENS:
                raise ValueError("command has too many tokens")
        self._finish()
        return self.tokens


def tokenize(text: str, *, powershell: bool) -> list[Token]:
    return _TokenReader(text, powershell=powershell).read()
