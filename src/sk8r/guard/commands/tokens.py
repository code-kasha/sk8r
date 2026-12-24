"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sk8r.guard.commands.token_helpers import read_group, scan_nested_in_body

UNKNOWN = "\x00"
VARIABLE = "\x01"
DEFAULT_SEP = "\x02"
MAX_TOKENS = 4_000
MAX_TOKEN_CHARS = 16_384

_BASH_OPERATOR = re.compile(r"[0-9]*[&]?>>?[|&]?|<<<|<<-?|[0-9]*<[>&]?|&&|\|\|?&?|;;?&?|[&()]")
_PS_OPERATOR = re.compile(r"[0-9*]?>>?(?:&[0-9])?|&&|\|\|?|[;&{}(),]")
_NAME = re.compile(r"\{([A-Za-z_][\w:]*)\}|((?:[A-Za-z]+:)?[A-Za-z_]\w*)")
_BRACE_DEFAULT = re.compile(r"\{([A-Za-z_]\w*):?-([^{}$`\\]*)\}")
_BRACE_ASSIGN = re.compile(r"\{([A-Za-z_]\w*):?=[^}]*\}")
_PS_TYPE_CAST = re.compile(r"\[[A-Za-z_][\w.\[\],]*\]")


@dataclass(frozen=True)
class Token:
    text: str
    operator: bool = False
    nested: tuple[str, ...] = ()
    quoted: bool = False
    has_brace: bool = False
    unquoted_var: bool = False


class _TokenReader:
    def __init__(self, text: str, *, powershell: bool) -> None:
        cleaned = text.replace(UNKNOWN, "").replace(VARIABLE, "").replace(DEFAULT_SEP, "").replace("\r\n", "\n")
        self.text = cleaned
        self.powershell = powershell
        self.escape = "`" if powershell else "\\"
        self.at = 0
        self.word_parts: list[str] | None = None
        self.word_len = 0
        self.word_quoted = False
        self.word_has_brace = False
        self.word_unquoted_var = False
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
            self.tokens.append(
                Token(
                    word,
                    nested=tuple(self.nested),
                    quoted=self.word_quoted,
                    has_brace=self.word_has_brace,
                    unquoted_var=self.word_unquoted_var,
                )
            )
        self.word_parts, self.word_len, self.nested = None, 0, []
        self.word_quoted, self.word_has_brace, self.word_unquoted_var = False, False, False

    def _group(self, close: str, opening: str = "") -> str:
        body, self.at = read_group(
            self.text, self.at, close, opening=opening, escape=self.escape, powershell=self.powershell
        )
        return body

    def _single_quoted(self) -> str:
        end = self.text.find("'", self.at)
        end = end if end >= 0 else len(self.text)
        found, self.at = self.text[self.at : end], end + 1
        if self.powershell and self.text[self.at : self.at + 1] == "'":
            self.at += 1
            return f"{found}'{self._single_quoted()}"
        return found

    def _ansi_c_quoted(self) -> str:
        parts: list[str] = []
        while self.at < len(self.text):
            ch = self.text[self.at]
            if ch == "'":
                self.at += 1
                break
            if ch == "\\" and self.at + 1 < len(self.text):
                nxt = self.text[self.at + 1]
                self.at += 2
                parts.append({"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'"}.get(nxt, nxt))
            else:
                parts.append(ch)
                self.at += 1
        return "".join(parts)

    def _dollar(self) -> str:
        self.at += 1
        following = self.text[self.at : self.at + 1]
        if following == "(":
            self.at += 1
            if not self.powershell and self.text[self.at : self.at + 1] == "(":
                self.at += 1
                self.nested.extend(scan_nested_in_body(self._group(")", "("), powershell=False))
                if self.text[self.at : self.at + 1] == ")":
                    self.at += 1
                return UNKNOWN
            self.nested.append(self._group(")", "("))
            return UNKNOWN
        if not self.powershell and following == "'":
            self.at += 1
            return self._ansi_c_quoted()
        if not self.powershell and (def_match := _BRACE_DEFAULT.match(self.text, self.at)):
            self.at = def_match.end()
            return f"{VARIABLE}{def_match[1]}{DEFAULT_SEP}{def_match[2]}{VARIABLE}"
        if not self.powershell and (assign_match := _BRACE_ASSIGN.match(self.text, self.at)):
            self.at = assign_match.end()
            return f"{VARIABLE}{assign_match[1]}{DEFAULT_SEP}{UNKNOWN}{VARIABLE}"
        if match := _NAME.match(self.text, self.at):
            self.at = match.end()
            name = match[1] or match[2]
            if not self.powershell and ":" in name:
                if match[1]:
                    return UNKNOWN
                self.at -= len(name) - name.index(":")
                name = name[: name.index(":")]
            return f"{VARIABLE}{name.lower() if self.powershell else name}{VARIABLE}"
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
        while self.at < len(self.text):
            char, following = self.text[self.at], self.text[self.at + 1 : self.at + 2]
            if char == '"' and not (self.powershell and following == '"'):
                self.at += 1
                break
            if char == '"' or (char == self.escape and (self.powershell or following in '$`"\\\n')):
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
            body_lines: list[str] = []
            while self.at < len(self.text):
                end = self.text.find("\n", self.at)
                end = end if end >= 0 else len(self.text)
                line, self.at = self.text[self.at : end], end + 1
                if (line.lstrip("\t") if strip_tabs else line) == mark:
                    break
                if not quoted_mark:
                    body_lines.append(line)
            if not quoted_mark and body_lines and (found := scan_nested_in_body("\n".join(body_lines), powershell=False)):
                self.tokens.append(Token("", nested=tuple(found)))
        self.documents.clear()

    def _operator(self, operator: str) -> None:
        self._finish()
        if not self.powershell and operator in ("<<", "<<-"):
            self.document_mark = operator == "<<-"
            self.tokens.append(Token("<<", operator=True))
        else:
            self.tokens.append(Token(operator, operator=True))

    def _powershell_part(self) -> bool:
        text, following = self.text, self.text[self.at + 1 : self.at + 2]
        char = text[self.at]
        if self.word_parts is None and char == "@" and following in ("'", '"') and following:
            end = text.find(f"\n{following}@", self.at)
            body = text[self.at + 2 : end if end >= 0 else len(text)].lstrip("\n")
            if following == '"':
                self.nested.extend(scan_nested_in_body(body, powershell=True))
            self._add(body if following == "'" else UNKNOWN, quoted=True)
            self.at = end + 3 if end >= 0 else len(text)
        elif text.startswith("<#", self.at):
            end = text.find("#>", self.at)
            self.at = end + 2 if end >= 0 else len(text)
        elif char == "@" and following == "(":
            self.at += 2
            self._operator("@(")
        elif self.word_parts is None and char == "[" and (cast := _PS_TYPE_CAST.match(text, self.at)):
            self.at = cast.end()
        else:
            return False
        return True

    def _step(self) -> None:
        char = self.text[self.at]
        pattern = _PS_OPERATOR if self.powershell else _BASH_OPERATOR
        if self.powershell and self._powershell_part():
            return
        if not self.powershell and self.word_parts is None and self.text.startswith("((", self.at):
            self.at += 2
            body = self._group(")", "(")
            if self.text[self.at : self.at + 1] == ")":
                self.at += 1
            if found := scan_nested_in_body(body, powershell=False):
                self.tokens.append(Token("", nested=tuple(found)))
            return
        if not self.powershell and char in "!@+?*" and self.text[self.at + 1 : self.at + 2] == "(":
            self.at += 2
            self._group(")", "(")
            self._add(UNKNOWN)
            return
        if char == self.escape:
            following = self.text[self.at + 1 : self.at + 2]
            if following != "\n":
                self._add(following, quoted=self.document_mark is not None)
            self.at += 2
        elif char == "'":
            self.at += 1
            self._add(self._single_quoted(), quoted=True)
        elif char == '"':
            self.at += 1
            self._add(self._double_quoted(), quoted=True)
        elif char == "$":
            val = self._dollar()
            self._add(val, unquoted_var=(not self.powershell and VARIABLE in val))
        elif char == "`" and not self.powershell:
            self._add(self._backquoted())
        elif char == "#" and self.word_parts is None:
            end = self.text.find("\n", self.at)
            self.at = end if end >= 0 else len(self.text)
        elif char in " \t\r\n":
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
