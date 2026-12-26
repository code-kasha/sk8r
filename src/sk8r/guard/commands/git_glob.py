"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High)
Date: 2026-12-26
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os

from sk8r.guard.commands.targets import GLOB_CHARS

PATTERN_CHARS = GLOB_CHARS if os.name == "nt" else GLOB_CHARS | {"\\"}
_STAR, _DIRS, _TO_SLASH, _ANY, _SET, _CHAR = range(6)
_Step = tuple[int, str, bool]


def _read_set(pattern: str, start: int) -> tuple[str, bool, int] | None:
    pos, chars, negated, has_class = start + 1, "", False, False
    if pattern[pos : pos + 1] in ("!", "^"):
        negated, pos = True, pos + 1
    first = pos
    while pos < len(pattern):
        if pattern[pos] == "]" and pos > first:
            return ("", True, pos + 1) if has_class else (chars, negated, pos + 1)
        if pattern.startswith("[:", pos) and (end := pattern.find(":]", pos + 2)) >= 0:
            has_class, pos = True, end + 2
            continue
        pos += pattern[pos] == "\\"
        low = pattern[pos : pos + 1]
        if pattern[pos + 1 : pos + 2] == "-" and pattern[pos + 2 : pos + 3] not in ("", "]"):
            pos += 2 + (pattern[pos + 2] == "\\")
            chars += low * 2 + low + pattern[pos : pos + 1]
        else:
            chars += low * 2
        pos += 1
    return None


def _parse(pattern: str, *, pathname: bool) -> list[_Step]:
    steps: list[_Step] = []
    pos = 0
    while pos < len(pattern):
        char = pattern[pos]
        if char == "*":
            end = pos
            while pattern[end : end + 1] == "*":
                end += 1
            if pathname and end - pos > 1 and pattern[end : end + 1] == "/":
                steps += [(_DIRS, "", False), (_TO_SLASH, "", False)]
                end += 1
            else:
                steps.append((_STAR, "", pathname and end - pos == 1))
            pos = end
            continue
        if char == "[" and (found := _read_set(pattern, pos)) is not None:
            chars, negated, pos = found
            steps.append((_SET, chars, negated))
            continue
        escaped = char == "\\" and pos + 1 < len(pattern)
        if escaped:
            pos += 1
            char = pattern[pos]
        steps.append((_ANY, "", pathname) if char == "?" and not escaped else (_CHAR, char, False))
        pos += 1
    return steps


def _in_set(char: str, ranges: str, negated: bool, *, icase: bool) -> bool:
    forms = {char, char.lower(), char.upper()} if icase else {char}
    pairs = list(zip(ranges[::2], ranges[1::2], strict=True))
    return any(any(low <= form <= high for low, high in pairs) != negated for form in forms)


class GitGlob:
    def __init__(self, pattern: str, *, pathname: bool, icase: bool) -> None:
        self.plain = pattern.casefold() if icase else pattern
        self.icase = icase
        self.steps = _parse(pattern, pathname=pathname)

    def _open(self, positions: set[int]) -> set[int]:
        found, todo = set(positions), list(positions)
        while todo:
            pos = todo.pop()
            kind = self.steps[pos][0] if pos < len(self.steps) else _CHAR
            skips = {_STAR: (pos + 1,), _DIRS: (pos + 1, pos + 2)}.get(kind, ())
            for skip in skips:
                if skip not in found:
                    found.add(skip)
                    todo.append(skip)
        return found

    def _after(self, pos: int, char: str) -> tuple[int, ...]:
        kind, text, flag = self.steps[pos]
        if kind == _STAR:
            return () if flag and char == "/" else (pos,)
        if kind == _TO_SLASH:
            return (pos, pos + 1) if char == "/" else (pos,)
        if kind == _ANY:
            return () if flag and char == "/" else (pos + 1,)
        if kind == _SET:
            return (pos + 1,) if _in_set(char, text, flag, icase=self.icase) else ()
        same = char.casefold() == text.casefold() if self.icase else char == text
        return (pos + 1,) if kind == _CHAR and same else ()

    def matches(self, path: str) -> bool:
        known = path.casefold() if self.icase else path
        if known == self.plain or known.startswith(self.plain + "/"):
            return True
        end, positions = len(self.steps), self._open({0})
        for char in path:
            if end in positions and char == "/":
                return True
            positions = self._open({nxt for pos in positions if pos < end for nxt in self._after(pos, char)})
            if not positions:
                return False
        return end in positions


def clean_pattern(pattern: str) -> tuple[int, str]:
    text = pattern.replace("\\", "/") if os.name == "nt" else pattern
    parts: list[str] = []
    up = 0
    for part in text.split("/"):
        if part == ".." and parts:
            parts = parts if parts == [parts[0]] and parts[0].endswith(":") else parts[:-1]
        elif part == "..":
            up += 1
        elif part not in ("", "."):
            parts.append(part)
    return up, "/".join(parts)
