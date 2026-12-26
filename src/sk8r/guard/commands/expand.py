"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path

from sk8r.guard.commands.tokens import (
    DEFAULT_SEP,
    MAX_TOKEN_CHARS,
    REQUIRED,
    UNKNOWN,
    VARIABLE,
    Token,
)

_VAR_RE = re.compile(rf"{VARIABLE}([^{VARIABLE}]+){VARIABLE}")
_CMD_VAR_RE = re.compile(r"[%!]([A-Za-z_][A-Za-z0-9_]*)[%!]")
MAX_EXPANSIONS = 64


def shell_path(path: Path | str, *, powershell: bool) -> str:
    text = str(path)
    return text if powershell or os.name != "nt" else text.replace("\\", "/")


def environment_value(name: str) -> str:
    return next((value for key, value in os.environ.items() if key == name), "")


def initial_env(
    cwd: Path | None, project_root: Path | None, *, powershell: bool
) -> dict[str, tuple[str, ...]]:
    temp, home = tempfile.gettempdir(), str(Path.home())
    raw = {"HOME": home, "TEMP": temp, "TMP": temp, "TMPDIR": temp}
    if cwd is not None:
        raw["PWD"] = str(cwd)
    if proj := os.environ.get("CLAUDE_PROJECT_DIR") or (str(project_root) if project_root else ""):
        raw["CLAUDE_PROJECT_DIR"] = proj
    if not powershell:
        return {k: (shell_path(v, powershell=False),) for k, v in raw.items()}
    if local_data := os.environ.get("LOCALAPPDATA"):
        raw["LOCALAPPDATA"] = local_data
    ps_env = {k.lower(): (v,) for k, v in raw.items()}
    ps_env.update({f"env:{k.lower()}": (v,) for k, v in raw.items()})
    ps_env.update({"env:userprofile": (home,), "null": ("",), "true": ("True",), "false": ("False",)})
    return ps_env


def _substitute(
    text: str, pattern: re.Pattern[str], resolve_fn: Callable[[str], tuple[str, ...]]
) -> tuple[str, ...]:
    matches = list(pattern.finditer(text))
    if not matches:
        return (text,)
    results, pos = [""], 0
    for match in matches:
        lit = text[pos : match.start()]
        results = [p + lit + v for p in results for v in resolve_fn(match.group(1))]
        if len(results) > MAX_EXPANSIONS or any(len(r) > MAX_TOKEN_CHARS for r in results):
            return (UNKNOWN,)
        pos = match.end()
    return tuple(p + text[pos:] for p in results)


def expand_vars(
    text: str, env: dict[str, tuple[str, ...]], cwds: list[Path | None],
    *, powershell: bool, cmd_mode: bool = False,
) -> tuple[str, ...]:
    if cmd_mode and ("%" in text or "!" in text):
        temp, home = tempfile.gettempdir(), str(Path.home())

        def _cmd_val(name: str) -> tuple[str, ...]:
            key = name.upper()
            if key == "CD":
                return tuple(str(c) if c is not None else UNKNOWN for c in cwds)
            if key in ("TEMP", "TMP"):
                return (temp,)
            return (home,) if key == "USERPROFILE" else (UNKNOWN,)

        return _substitute(text, _CMD_VAR_RE, _cmd_val)

    def _var_val(raw_name: str) -> tuple[str, ...]:
        if DEFAULT_SEP in raw_name:
            name, default = raw_name.split(DEFAULT_SEP, 1)
            if default == UNKNOWN:
                return (UNKNOWN,)
            key = name.lower() if powershell else name
            if default == REQUIRED:
                return tuple(v for v in env.get(key, ()) if v) or (UNKNOWN,)
            if key in env:
                return tuple(default if v == "" else v for v in env[key])
            env_val = environment_value(name)
            return (shell_path(env_val, powershell=powershell),) if env_val else (default,)
        if raw_name in ("PWD", "pwd"):
            return tuple(shell_path(c, powershell=powershell) if c is not None else UNKNOWN for c in cwds)
        return env.get(raw_name.lower() if powershell else raw_name, (UNKNOWN,))

    return _substitute(text, _VAR_RE, _var_val)


def variable_names(text: str, *, powershell: bool) -> set[str]:
    names = {name.split(DEFAULT_SEP, 1)[0] for name in _VAR_RE.findall(text)}
    return {name.lower() for name in names} if powershell else names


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
    return [*items, body[start:]]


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
    elif (
        len(left) == len(right) == 1
        and left.isascii() and right.isascii() and left.isalpha() and right.isalpha()
    ):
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


def _is_ps_literal(tok: Token) -> bool:
    return not tok.operator and (tok.quoted or VARIABLE in tok.text) and "+" not in tok.text


def is_ps_literal_list(inner: list[Token]) -> bool:
    if not inner:
        return True
    return len(inner) % 2 == 1 and all(
        (t.operator and t.text == ",") if i % 2 else _is_ps_literal(t)
        for i, t in enumerate(inner)
    )


def expand_stmt_tokens(
    tokens: list[Token], env: dict[str, tuple[str, ...]], cwds: list[Path | None],
    *, powershell: bool, cmd_mode: bool,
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
            nxt = tokens[end + 1] if end + 1 < len(tokens) else None
            has_dot = nxt is not None and not nxt.operator and nxt.text.startswith(".")
            idx = end + (2 if has_dot else 1)
            continue
        if powershell and tok.operator and tok.text == ",":
            words.append(",")
        elif tok.operator:
            stdin_script |= tok.text in ("<<", "<<<")
            is_redir = tok.text.endswith((">", "<", ">|", ">&", "<&"))
            if is_redir and idx + 1 < len(tokens) and not tokens[idx + 1].operator:
                idx += 1
        else:
            var_vals = expand_vars(tok.text, env, cwds, powershell=powershell, cmd_mode=cmd_mode)
            safe_vals = tuple(UNKNOWN if VARIABLE in item else item for item in var_vals)
            split_unquoted = not powershell and tok.unquoted_var
            for item in safe_vals:
                parts = (item.split() or [""]) if (split_unquoted and item != UNKNOWN) else (item,)
                for part in parts:
                    words.extend(expand_braces(part) if (not powershell and tok.has_brace) else (part,))
        idx += 1
    return words, None, stdin_script
