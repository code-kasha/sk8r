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
from collections.abc import Callable
from pathlib import Path

from sk8r.guard.commands.tokens import DEFAULT_SEP, UNKNOWN, VARIABLE, Token

_VAR_RE = re.compile(rf"{VARIABLE}([^{VARIABLE}]+){VARIABLE}")
_CMD_VAR_RE = re.compile(r"%([A-Za-z_][A-Za-z0-9_]*)%")
MAX_EXPANSIONS = 64


def initial_env(cwd: Path, project_root: Path | None, *, powershell: bool) -> dict[str, tuple[str, ...]]:
    temp, home = tempfile.gettempdir(), str(Path.home())
    raw = {"HOME": home, "PWD": str(cwd), "TEMP": temp, "TMP": temp, "TMPDIR": temp}
    if project_dir := os.environ.get("CLAUDE_PROJECT_DIR") or (str(project_root) if project_root else ""):
        raw["CLAUDE_PROJECT_DIR"] = project_dir
    if not powershell:
        return {k: (v,) for k, v in raw.items()}
    ps_env = {k.lower(): (v,) for k, v in raw.items()}
    ps_env.update({f"env:{k.lower()}": (v,) for k, v in raw.items()})
    ps_env.update({"env:userprofile": (home,), "null": ("",), "true": ("True",), "false": ("False",)})
    return ps_env


def _substitute(text: str, pattern: re.Pattern[str], resolve_fn: Callable[[str], tuple[str, ...]]) -> tuple[str, ...]:
    matches = list(pattern.finditer(text))
    if not matches:
        return (text,)
    results, pos = [""], 0
    for match in matches:
        literal = text[pos : match.start()]
        values = resolve_fn(match.group(1))
        results = [prefix + literal + val for prefix in results for val in values]
        if len(results) > MAX_EXPANSIONS:
            return (UNKNOWN,)
        pos = match.end()
    tail = text[pos:]
    return tuple(prefix + tail for prefix in results)


def expand_vars(
    text: str, env: dict[str, tuple[str, ...]], cwds: list[Path | None], *, powershell: bool, cmd_mode: bool = False
) -> tuple[str, ...]:
    if cmd_mode and "%" in text:
        temp, home = tempfile.gettempdir(), str(Path.home())
        def _cmd_val(name: str) -> tuple[str, ...]:
            key = name.upper()
            if key == "CD":
                return tuple(str(c) if c is not None else UNKNOWN for c in cwds)
            return (temp,) if key in ("TEMP", "TMP") else ((home,) if key == "USERPROFILE" else (UNKNOWN,))
        return _substitute(text, _CMD_VAR_RE, _cmd_val)

    def _var_val(raw_name: str) -> tuple[str, ...]:
        if DEFAULT_SEP in raw_name:
            name, default = raw_name.split(DEFAULT_SEP, 1)
            if default == UNKNOWN:
                return (UNKNOWN,)
            key = name.lower() if powershell else name
            if key in env:
                return tuple(default if v == "" else v for v in env[key])
            env_val = os.environ.get(name)
            return (env_val,) if env_val not in (None, "") else (default,)
        if raw_name in ("PWD", "pwd"):
            return tuple(str(c) if c is not None else UNKNOWN for c in cwds)
        return env.get(raw_name.lower() if powershell else raw_name, (UNKNOWN,))

    return _substitute(text, _VAR_RE, _var_val)


def _split_brace_items(body: str) -> list[str]:
    items, depth, start = [], 0, 0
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
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                if has_comma or ".." in text[start + 1 : idx]:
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
        a, b, fmt = int(left), int(right), str
    elif len(left) == len(right) == 1 and left.isascii() and right.isascii() and left.isalpha() and right.isalpha():
        a, b, fmt = ord(left), ord(right), chr
    else:
        return None
    if abs(b - a) // step + 1 > max_items:
        return None
    direction = 1 if a <= b else -1
    return [fmt(v) for v in range(a, b + direction, direction * step)]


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
            if expanded == UNKNOWN or len(results) >= max_items:
                return (UNKNOWN,)
            results.append(expanded)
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
    non_comma = [tok for tok in inner if not (tok.operator and tok.text == ",")]
    if not non_comma:
        return True
    if any(tok.operator for tok in inner if tok.text != ","):
        return False
    if len(non_comma) == 1:
        return non_comma[0].quoted or VARIABLE in non_comma[0].text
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


def expand_stmt_tokens(
    tokens: list[Token],
    env: dict[str, tuple[str, ...]],
    cwds: list[Path | None],
    *,
    powershell: bool,
    cmd_mode: bool,
    eval_group_fn: Callable[[list[Token]], tuple[list[str], object]],
) -> tuple[list[str], object, bool]:
    words, stdin_script, idx = [], False, 0
    while idx < len(tokens):
        tok = tokens[idx]
        if powershell and tok.operator and tok.text in ("(", "@("):
            end = find_matching_paren(tokens, idx)
            vals, issue = eval_group_fn(tokens[idx + 1 : end])
            if issue is not None:
                return [], issue, stdin_script
            words.extend(vals)
            idx = end + 1 + (1 if end + 1 < len(tokens) and not tokens[end + 1].operator and tokens[end + 1].text.startswith(".") else 0)
            continue
        if powershell and tok.operator and tok.text == ",":
            words.append(",")
        elif tok.operator:
            stdin_script |= tok.text in ("<<", "<<<")
            if tok.text.endswith((">", "<", ">|", ">&", "<&")) and idx + 1 < len(tokens) and not tokens[idx + 1].operator:
                idx += 1
        else:
            var_vals = expand_vars(tok.text, env, cwds, powershell=powershell, cmd_mode=cmd_mode)
            expanded = [p for item in var_vals for p in ((item.split() or [""]) if (not powershell and tok.unquoted_var and item != UNKNOWN) else (item,))]
            words.extend(b for item in expanded for b in (expand_braces(item) if (not powershell and tok.has_brace) else (item,)))
        idx += 1
    return words, None, stdin_script
