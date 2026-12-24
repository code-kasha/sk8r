"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from sk8r.guard.commands.tokens import Token

_OPENERS = frozenset({"if", "while", "until", "for", "select", "case"})
_CLOSERS = frozenset({"fi", "done", "esac"})
_CONTINUES = frozenset({"then", "else", "elif", "do", "!", "time"})
_CASE_BREAKS = frozenset({";;", ";&", ";;&"})


def _in_braces(tokens: list[Token]) -> set[int]:
    inside: set[int] = set()
    depth = 0
    for tok in tokens:
        if tok.operator and tok.text == "}":
            depth -= 1
        if depth != 0:
            inside.add(id(tok))
        if depth < 0:
            depth = len(tokens) + 1
        if tok.operator and tok.text == "{":
            depth += 1
    return inside


def tokens_in_blocks(tokens: list[Token], *, powershell: bool) -> set[int]:
    if powershell:
        return _in_braces(tokens)
    inside: set[int] = set()
    depth, starts_command, in_pattern, names_function = 0, True, False, False
    lost = len(tokens) + 1
    for tok in tokens:
        word = "" if tok.operator or tok.quoted else tok.text
        if in_pattern and word != "esac":
            in_pattern = not (tok.operator and tok.text == ")")
            starts_command = not in_pattern
        elif names_function:
            names_function, starts_command = False, True
        elif tok.operator:
            if tok.text in ("{", "}"):
                depth = lost if not starts_command else depth + (1 if tok.text == "{" else -1)
            elif tok.text in ("(", ")"):
                depth += 1 if tok.text == "(" else -1
            in_pattern = tok.text in _CASE_BREAKS
            starts_command = not tok.text.endswith(("<", ">", ">&", "<&", ">|"))
        elif (starts_command or in_pattern) and word in _CLOSERS:
            depth, in_pattern, starts_command = depth - 1, False, False
        elif starts_command and word in _OPENERS:
            depth += 1
            in_pattern, starts_command = word == "case", word in ("if", "while", "until")
        elif starts_command and word == "function":
            names_function = True
        elif starts_command and word == "coproc":
            depth = lost
        else:
            starts_command = starts_command and word in _CONTINUES
        if depth < 0:
            depth = lost
        if depth:
            inside.add(id(tok))
    return inside
