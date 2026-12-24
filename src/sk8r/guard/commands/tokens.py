"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
from dataclasses import dataclass

UNKNOWN = "\x00"
VARIABLE = "\x01"

_BASH_OPERATOR = re.compile(r"[0-9]*[&]?>>?[|&]?|<<<|<<-?|[0-9]*<[>&]?|&&|\|\|?&?|;;?&?|[&()]")
_PS_OPERATOR = re.compile(r"[0-9*]?>>?(?:&[0-9])?|&&|\|\|?|[;&{}(),]")
_NAME = re.compile(r"\{([A-Za-z_][\w:]*)\}|((?:[A-Za-z]+:)?[A-Za-z_]\w*)")


@dataclass(frozen=True)
class Token:
    text: str
    operator: bool = False
    nested: tuple[str, ...] = ()
    quoted: bool = False


class _TokenReader:
    def __init__(self, text: str, *, powershell: bool) -> None:
        self.text = text.replace(UNKNOWN, "").replace(VARIABLE, "").replace("\r\n", "\n")
        self.powershell = powershell
        self.escape = "`" if powershell else "\\"
        self.at = 0
        self.word: str | None = None
        self.word_quoted = False
        self.nested: list[str] = []
        self.tokens: list[Token] = []
        self.documents: list[tuple[str, bool]] = []
        self.document_mark: bool | None = None

    def _add(self, text: str, *, quoted: bool = False) -> None:
        self.word = (self.word or "") + text
        if quoted:
            self.word_quoted = True

    def _finish(self) -> None:
        if self.word is None:
            return
        if self.document_mark is not None:
            self.documents.append((self.word, self.document_mark))
            self.document_mark = None
        else:
            self.tokens.append(
                Token(self.word, nested=tuple(self.nested), quoted=self.word_quoted)
            )
        self.word, self.nested, self.word_quoted = None, [], False

    def _skip_quoted_in_group(self, quote: str) -> None:
        self.at += 1
        while self.at < len(self.text):
            char = self.text[self.at]
            if char == self.escape and quote == '"':
                self.at += 2
                continue
            if char == quote:
                if self.powershell and self.text[self.at + 1 : self.at + 2] == quote:
                    self.at += 2
                    continue
                self.at += 1
                return
            self.at += 1

    def _group(self, close: str, opening: str = "") -> str:
        depth, start = 1, self.at
        while self.at < len(self.text):
            char = self.text[self.at]
            if char == self.escape and close != self.escape:
                self.at += 2
                continue
            if char in "'\"" and close == ")":
                self._skip_quoted_in_group(char)
                continue
            self.at += 1
            if opening and char == opening:
                depth += 1
            elif char == close:
                depth -= 1
                if not depth:
                    return self.text[start : self.at - 1]
        return self.text[start:]

    def _single_quoted(self) -> str:
        end = self.text.find("'", self.at)
        end = end if end >= 0 else len(self.text)
        found, self.at = self.text[self.at : end], end + 1
        if self.powershell and self.text[self.at : self.at + 1] == "'":
            self.at += 1
            return f"{found}'{self._single_quoted()}"
        return found

    def _dollar(self) -> str:
        self.at += 1
        following = self.text[self.at : self.at + 1]
        if following == "(":
            self.at += 1
            self.nested.append(self._group(")", "("))
            return UNKNOWN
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
        found = ""
        while self.at < len(self.text):
            char, following = self.text[self.at], self.text[self.at + 1 : self.at + 2]
            if char == '"' and not (self.powershell and following == '"'):
                self.at += 1
                break
            if char == '"' or (char == self.escape and (self.powershell or following in '$`"\\\n')):
                found += following.strip("\n")
                self.at += 2
            elif char == "$":
                found += self._dollar()
            elif char == "`" and not self.powershell:
                found += self._backquoted()
            else:
                found += char
                self.at += 1
        return found

    def _backquoted(self) -> str:
        self.at += 1
        self.nested.append(self._group("`"))
        return UNKNOWN

    def _skip_documents(self) -> None:
        for mark, strip_tabs in self.documents:
            while self.at < len(self.text):
                end = self.text.find("\n", self.at)
                end = end if end >= 0 else len(self.text)
                line, self.at = self.text[self.at : end], end + 1
                if (line.lstrip("\t") if strip_tabs else line) == mark:
                    break
        self.documents.clear()

    def _operator(self, operator: str) -> None:
        self._finish()
        if not self.powershell and operator in ("<<", "<<-"):
            self.document_mark = operator == "<<-"
        else:
            self.tokens.append(Token(operator, operator=True))

    def _powershell_part(self) -> bool:
        text, following = self.text, self.text[self.at + 1 : self.at + 2]
        char = text[self.at]
        if self.word is None and char == "@" and following in ("'", '"') and following:
            end = text.find(f"\n{following}@", self.at)
            body = text[self.at + 2 : end if end >= 0 else len(text)].lstrip("\n")
            self._add(body if following == "'" else UNKNOWN, quoted=True)
            self.at = end + 3 if end >= 0 else len(text)
        elif text.startswith("<#", self.at):
            end = text.find("#>", self.at)
            self.at = end + 2 if end >= 0 else len(text)
        elif char == "@" and following == "(":
            self.at += 2
            self.nested.append(self._group(")", "("))
            self._add(UNKNOWN)
        else:
            return False
        return True

    def _step(self) -> None:
        char = self.text[self.at]
        pattern = _PS_OPERATOR if self.powershell else _BASH_OPERATOR
        if self.powershell and self._powershell_part():
            return
        if char == self.escape:
            following = self.text[self.at + 1 : self.at + 2]
            if following != "\n":
                self._add(following)
            self.at += 2
        elif char == "'":
            self.at += 1
            self._add(self._single_quoted(), quoted=True)
        elif char == '"':
            self.at += 1
            self._add(self._double_quoted(), quoted=True)
        elif char == "$":
            self._add(self._dollar())
        elif char == "`" and not self.powershell:
            self._add(self._backquoted())
        elif char == "#" and self.word is None:
            end = self.text.find("\n", self.at)
            self.at = end if end >= 0 else len(self.text)
        elif char in " \t\r\n":
            self._finish()
            self.at += 1
            if char == "\n":
                self.tokens.append(Token("\n", operator=True))
                self._skip_documents()
        elif (match := pattern.match(self.text, self.at)) and not (
            self.word is not None and match[0][0].isdigit()
        ):
            self.at = match.end()
            self._operator(match[0])
        elif (
            not self.powershell
            and char in "{}"
            and self.word is None
            and self.text[self.at + 1 : self.at + 2] in (" ", "\t", "\n", ";", "")
        ):
            self.at += 1
            self._operator(char)
        else:
            self._add(char)
            self.at += 1

    def read(self) -> list[Token]:
        while self.at < len(self.text):
            self._step()
        self._finish()
        return self.tokens


def tokenize(text: str, *, powershell: bool) -> list[Token]:
    return _TokenReader(text, powershell=powershell).read()
