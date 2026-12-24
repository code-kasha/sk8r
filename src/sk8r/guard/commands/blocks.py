"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from sk8r.guard.commands.expand import find_matching_paren
from sk8r.guard.commands.tokens import UNKNOWN, VARIABLE, Token

_OPENERS = frozenset({"if", "while", "until", "for", "select", "case"})
_CLOSERS = {"if": "fi", "case": "esac"}
_CLOSING_WORDS = frozenset({"fi", "done", "esac"})
_CONTINUES = frozenset({"then", "else", "elif", "do", "!", "time"})
_AFTER_CLOSING = _CLOSING_WORDS | {"then", "else", "elif", "do"}
_LIST_SEPS = frozenset({"&&", "||", "|", "|&"})
_CASE_BREAKS = frozenset({";;", ";&", ";;&"})
_OWN_PROCESS_SEPS = frozenset({"|", "|&", "&"})
_REDIRECTS = ("<", ">", ">&", "<&", ">|")

_BASH_REPEAT = frozenset({"for", "while", "until", "function", "trap"})
_INDIRECT_CALLS = frozenset({"function", "filter", "eval", "trap", "iex", "invoke-expression"})
_PS_REPEAT = frozenset({"for", "foreach", "foreach-object", "%", "while", "do", "function", "filter", "trap"})

@dataclass(frozen=True)
class LoopBody:
    start: int
    end: int
    keeps_value: bool


@dataclass(frozen=True)
class BlockScan:
    inside: set[int]
    loops: dict[int, LoopBody]
    levels: list[int]
    breaks: set[int]


@dataclass
class LoopValues:
    positions: dict[int, int] = field(default_factory=dict)
    bodies: dict[str, list[LoopBody]] = field(default_factory=dict)
    may_be_empty: set[str] = field(default_factory=set)
    exports: dict[str, list[LoopBody]] = field(default_factory=dict)

    def empty_at(self, position: int | None) -> set[str]:
        return {
            name for name in self.may_be_empty
            if position is None or not any(b.start <= position < b.end for b in self.bodies.get(name, ()))
        }

    def exported_for(self, tokens: list[Token], exported: dict[str, bool]) -> dict[str, bool]:
        position = self.positions.get(id(tokens[0])) if tokens else None
        if position is None or not self.exports:
            return exported
        return exported | {
            name: True for name, bodies in self.exports.items() if any(b.start <= position < b.end for b in bodies)
        }

    def exports_all(self, position: int) -> bool:
        return any(b.start <= position < b.end for b in self.exports.get("*", ()))

    def end_exports(self, name: str, position: int | None) -> None:
        end = 0 if position is None else position
        self.exports[name] = [replace(b, end=min(b.end, end)) for b in self.exports.get(name, ())]

    def env_for(self, tokens: list[Token], env: dict[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
        names = self.empty_at(self.positions.get(id(tokens[0])) if tokens else None)
        added = {name: (*env[name], "") for name in names if env.get(name, (UNKNOWN,)) != (UNKNOWN,)}
        return {**env, **added} if added else env

    def without_values(self, text: str, position: int | None) -> str:
        for name in self.empty_at(position) if VARIABLE in text else ():
            text = text.replace(f"{VARIABLE}{name}{VARIABLE}", "")
        return text


def chain_from(tokens: list[Token], start: int) -> LoopBody | None:
    index, joined = start, False
    while index < len(tokens):
        tok = tokens[index]
        if tok.operator and tok.text == "(":
            index = find_matching_paren(tokens, index)
        elif tok.operator and tok.text == "&&":
            joined, index = True, _skip_newlines(tokens, index + 1) - 1
        elif tok.operator and not tok.text.endswith(_REDIRECTS):
            break
        index += 1
    return LoopBody(start, index, True) if joined else None


def _skip_newlines(tokens: list[Token], index: int) -> int:
    while index < len(tokens) and tokens[index].operator and tokens[index].text == "\n":
        index += 1
    return index


def _runs_in_own_process(tokens: list[Token], index: int) -> bool:
    while index < len(tokens):
        tok = tokens[index]
        if tok.operator and tok.text == "(":
            index = find_matching_paren(tokens, index)
        elif tok.operator and not tok.text.endswith(_REDIRECTS):
            return tok.text in _OWN_PROCESS_SEPS
        index += 1
    return False


def in_background(tokens: list[Token], levels: list[int], index: int) -> bool:
    level = levels[index] if index < len(tokens) else 0
    while index < len(tokens):
        tok = tokens[index]
        if levels[index] < level:
            return False
        if levels[index] > level or (tok.operator and tok.text in (")", "}")):
            pass
        elif tok.operator and tok.text in _LIST_SEPS:
            index = _skip_newlines(tokens, index + 1) - 1
        elif tok.operator and not tok.text.endswith(_REDIRECTS):
            return tok.text == "&"
        index += 1
    return False


def _scan_braces(tokens: list[Token]) -> BlockScan:
    inside: set[int] = set()
    loops: dict[int, LoopBody] = {}
    headers = {
        _skip_newlines(tokens, find_matching_paren(tokens, i + 1) + 1): tokens[i + 2]
        for i, tok in enumerate(tokens[:-2])
        if not tok.operator and not tok.quoted and tok.text.lower() == "foreach"
        and tokens[i + 1].operator and tokens[i + 1].text == "("
    }
    opened: list[int] = []
    levels: list[int] = []
    depth = 0
    for index, tok in enumerate(tokens):
        if tok.operator and tok.text == "}":
            depth -= 1
            start = opened.pop() if opened else -1
            if start in headers:
                loops[id(headers[start])] = LoopBody(start, index, True)
        if depth != 0:
            inside.add(id(tok))
        if depth < 0:
            depth = len(tokens) + 1
        if tok.operator and tok.text == "{":
            depth += 1
            opened.append(index)
        levels.append(depth)
    return BlockScan(inside, loops, levels, set())


def scan_blocks(tokens: list[Token], *, powershell: bool) -> BlockScan:
    if powershell:
        return _scan_braces(tokens)
    inside: set[int] = set()
    loops: dict[int, LoopBody] = {}
    opened: list[tuple[str, int]] = []
    levels: list[int] = []
    breaks: set[int] = set()
    depth, starts_command, in_pattern, names_function, closed = 0, True, False, False, False
    lost = len(tokens) + 1
    for index, tok in enumerate(tokens):
        word = "" if tok.operator or tok.quoted else tok.text
        before = depth
        starts_command |= closed and word in _AFTER_CLOSING
        closed = False
        if (starts_command and word in ("else", "elif")) or (tok.operator and tok.text in _CASE_BREAKS):
            breaks.add(index)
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
            starts_command = not tok.text.endswith(_REDIRECTS)
        elif (starts_command or in_pattern) and word in _CLOSING_WORDS:
            depth, in_pattern, starts_command, closed = depth - 1, False, False, True
            opener, start = opened.pop() if opened else ("", 0)
            if _CLOSERS.get(opener, "done") != word:
                depth = lost
            elif opener in ("for", "select") and depth < lost:
                loops[id(tokens[start])] = LoopBody(start + 1, index, not _runs_in_own_process(tokens, index + 1))
        elif starts_command and word in _OPENERS:
            depth += 1
            opened.append((word, index))
            in_pattern, starts_command = word == "case", word in ("if", "while", "until")
        elif starts_command and word == "function":
            names_function = True
        elif starts_command and word == "coproc":
            depth = lost
        else:
            starts_command = starts_command and word in _CONTINUES
        if depth < 0:
            depth = lost
        if depth and (before or word not in _OPENERS or depth >= lost):
            inside.add(id(tok))
        levels.append(min(depth, lost))
    for key, body in loops.items():
        if in_background(tokens, levels, body.end + 1):
            loops[key] = replace(body, keeps_value=False)
    return BlockScan(inside, loops, levels, breaks)


def rest_of_block(scan: BlockScan, start: int) -> LoopBody | None:
    level = scan.levels[start]
    if level > len(scan.levels):
        return None
    end = start
    while end < len(scan.levels) and level <= scan.levels[end] <= len(scan.levels):
        if end in scan.breaks and scan.levels[end] == level:
            break
        end += 1
    return LoopBody(start, end, True)


def has_repeatable(tokens: list[Token], *, powershell: bool) -> bool:
    kws = _PS_REPEAT if powershell else _BASH_REPEAT
    for tok in tokens:
        if not tok.operator and (tok.text.lower() if powershell else tok.text) in kws:
            return True
        if tok.operator and powershell and tok.text in ("{", "&"):
            return True
    return has_indirect_calls(tokens, powershell=powershell)


def has_indirect_calls(tokens: list[Token], *, powershell: bool) -> bool:
    for i, tok in enumerate(tokens):
        if not tok.operator and (tok.text.lower() if powershell else tok.text) in _INDIRECT_CALLS:
            return True
        if (
            tok.operator and not powershell and tok.text == "("
            and i + 1 < len(tokens) and tokens[i + 1].operator and tokens[i + 1].text == ")"
        ):
            return True
    return False
