"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from sk8r.guard.commands.tokens import DEFAULT_SEP, UNKNOWN, VARIABLE, Token

_VAR_RE = re.compile(rf"{VARIABLE}([^{VARIABLE}]+){VARIABLE}")
_CMD_VAR_RE = re.compile(r"%([A-Za-z_][A-Za-z0-9_]*)%")
MAX_EXPANSIONS = 64


def initial_env(cwd: Path, project_root: Path | None, *, powershell: bool) -> dict[str, tuple[str, ...]]:
    temp = tempfile.gettempdir()
    home = str(Path.home())
    raw = {"HOME": home, "PWD": str(cwd), "TEMP": temp, "TMP": temp, "TMPDIR": temp}
    if project_dir := os.environ.get("CLAUDE_PROJECT_DIR") or (str(project_root) if project_root else ""):
        raw["CLAUDE_PROJECT_DIR"] = project_dir
    if powershell:
        ps_env = {k.lower(): (v,) for k, v in raw.items()}
        for k, v in raw.items():
            ps_env[f"env:{k.lower()}"] = (v,)
        ps_env["env:userprofile"] = (home,)
        ps_env["null"] = ("",)
        ps_env["true"] = ("True",)
        ps_env["false"] = ("False",)
        return ps_env
    return {k: (v,) for k, v in raw.items()}


def expand_vars(
    text: str,
    env: dict[str, tuple[str, ...]],
    cwds: list[Path | None],
    *,
    powershell: bool,
    cmd_mode: bool = False,
) -> tuple[str, ...]:
    if cmd_mode and "%" in text:
        return _expand_cmd_vars(text, cwds)
    matches = list(_VAR_RE.finditer(text))
    if not matches:
        return (text,)
    results = [""]
    pos = 0
    for match in matches:
        literal = text[pos : match.start()]
        raw_name = match.group(1)
        if DEFAULT_SEP in raw_name:
            name, default = raw_name.split(DEFAULT_SEP, 1)
            key = name.lower() if powershell else name
            if key in env:
                values = tuple(default if v == "" else v for v in env[key])
            elif (env_val := os.environ.get(name)) not in (None, ""):
                values = (env_val,)
            else:
                values = (default,)
        elif raw_name in ("PWD", "pwd"):
            values = tuple(str(c) if c is not None else UNKNOWN for c in cwds)
        else:
            key = raw_name.lower() if powershell else raw_name
            values = env.get(key, (UNKNOWN,))
        results = [prefix + literal + val for prefix in results for val in values]
        if len(results) > MAX_EXPANSIONS:
            return (UNKNOWN,)
        pos = match.end()
    tail = text[pos:]
    return tuple(prefix + tail for prefix in results)


def _expand_cmd_vars(text: str, cwds: list[Path | None]) -> tuple[str, ...]:
    matches = list(_CMD_VAR_RE.finditer(text))
    if not matches:
        return (text,)
    results = [""]
    pos = 0
    temp = tempfile.gettempdir()
    home = str(Path.home())
    for match in matches:
        literal = text[pos : match.start()]
        key = match.group(1).upper()
        if key == "CD":
            values = tuple(str(c) if c is not None else UNKNOWN for c in cwds)
        elif key in ("TEMP", "TMP"):
            values = (temp,)
        elif key == "USERPROFILE":
            values = (home,)
        else:
            values = (UNKNOWN,)
        results = [prefix + literal + val for prefix in results for val in values]
        if len(results) > MAX_EXPANSIONS:
            return (UNKNOWN,)
        pos = match.end()
    tail = text[pos:]
    return tuple(prefix + tail for prefix in results)


def _split_brace_items(body: str) -> list[str]:
    items: list[str] = []
    depth, start = 0, 0
    for idx, ch in enumerate(body):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif ch == "," and depth == 0:
            items.append(body[start:idx])
            start = idx + 1
    items.append(body[start:])
    return items


def _find_brace_span(text: str) -> tuple[int, int] | None:
    depth, start, has_comma = 0, -1, False
    for idx, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start, has_comma = idx, False
            depth += 1
        elif ch == "}":
            if depth > 0:
                depth -= 1
                if depth == 0 and start >= 0:
                    body = text[start + 1 : idx]
                    if has_comma or ".." in body:
                        return start, idx
                    start = -1
        elif ch == "," and depth == 1:
            has_comma = True
    return None


def _expand_range(body: str, *, max_items: int) -> list[str] | None:
    parts = body.split("..")
    if len(parts) not in (2, 3):
        return None
    step = 1
    if len(parts) == 3:
        if not re.fullmatch(r"-?\d+", parts[2]) or int(parts[2]) == 0:
            return None
        step = abs(int(parts[2]))
    left, right = parts[0], parts[1]
    if re.fullmatch(r"-?\d+", left) and re.fullmatch(r"-?\d+", right):
        a, b = int(left), int(right)
        direction = 1 if a <= b else -1
        if abs(b - a) // step + 1 > max_items:
            return None
        return [str(v) for v in range(a, b + direction, direction * step)]
    if len(left) == 1 and len(right) == 1 and left.isascii() and right.isascii() and left.isalpha() and right.isalpha():
        a, b = ord(left), ord(right)
        direction = 1 if a <= b else -1
        if abs(b - a) // step + 1 > max_items:
            return None
        return [chr(v) for v in range(a, b + direction, direction * step)]
    return None


def expand_braces(word: str, *, max_items: int = MAX_EXPANSIONS) -> tuple[str, ...]:
    span = _find_brace_span(word)
    if span is None:
        return (word,)
    start, end = span
    prefix, body, suffix = word[:start], word[start + 1 : end], word[end + 1 :]
    items = _split_brace_items(body)
    if len(items) == 1 and ".." in body:
        expanded_range = _expand_range(body, max_items=max_items)
        if expanded_range is None:
            return (UNKNOWN,)
        items = expanded_range
    results: list[str] = []
    for item in items:
        for expanded in expand_braces(prefix + item + suffix, max_items=max_items):
            if expanded == UNKNOWN:
                return (UNKNOWN,)
            results.append(expanded)
            if len(results) > max_items:
                return (UNKNOWN,)
    return tuple(results)


def find_matching_paren(tokens: list[Token], start: int) -> int:
    depth, idx = 1, start + 1
    while idx < len(tokens):
        if tokens[idx].operator and tokens[idx].text in ("(", "@("):
            depth += 1
        elif tokens[idx].operator and tokens[idx].text == ")":
            depth -= 1
            if depth == 0:
                return idx
        idx += 1
    return len(tokens)


def is_ps_literal_list(inner: list[Token]) -> bool:
    if not inner:
        return True
    non_comma = [tok for tok in inner if not (tok.operator and tok.text == ",")]
    if not non_comma:
        return True
    if any(tok.operator for tok in inner if tok.text != ","):
        return False
    if len(non_comma) == 1:
        tok = non_comma[0]
        return tok.quoted or VARIABLE in tok.text
    expect_item = True
    for tok in inner:
        if tok.operator and tok.text == ",":
            if expect_item:
                return False
            expect_item = True
        else:
            if not expect_item or not (tok.quoted or VARIABLE in tok.text):
                return False
            expect_item = False
    return not expect_item
