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

from sk8r.guard.commands.context import normalize_shell_path
from sk8r.guard.commands.tokens import UNKNOWN, VARIABLE, Token

_VAR_RE = re.compile(rf"{VARIABLE}([^{VARIABLE}]+){VARIABLE}")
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
) -> tuple[str, ...]:
    matches = list(_VAR_RE.finditer(text))
    if not matches:
        return (text,)
    results = [""]
    pos = 0
    for match in matches:
        literal = text[pos : match.start()]
        name = match.group(1)
        if name in ("PWD", "pwd"):
            values = tuple(str(c) if c is not None else UNKNOWN for c in cwds)
        else:
            key = name.lower() if powershell else name
            values = env.get(key, (UNKNOWN,))
        results = [prefix + literal + val for prefix in results for val in values]
        if len(results) > MAX_EXPANSIONS:
            return (UNKNOWN,)
        pos = match.end()
    tail = text[pos:]
    return tuple(prefix + tail for prefix in results)


def _split_brace_items(body: str) -> list[str]:
    items: list[str] = []
    depth = 0
    start = 0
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
    depth = 0
    start = -1
    has_comma = False
    for idx, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = idx
                has_comma = False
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


def expand_braces(word: str, *, max_items: int = MAX_EXPANSIONS) -> tuple[str, ...]:
    span = _find_brace_span(word)
    if span is None:
        return (word,)
    start, end = span
    prefix, body, suffix = word[:start], word[start + 1 : end], word[end + 1 :]
    items = _split_brace_items(body)
    if len(items) == 1 and ".." in body:
        return (UNKNOWN,)
    results: list[str] = []
    for item in items:
        for expanded in expand_braces(prefix + item + suffix, max_items=max_items):
            results.append(expanded)
            if len(results) > max_items:
                return (UNKNOWN,)
    return tuple(results)


def find_matching_paren(tokens: list[Token], start: int) -> int:
    depth = 1
    idx = start + 1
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


def extract_ps_cd_target(args: list[str]) -> str | None:
    idx = 0
    while idx < len(args):
        arg = args[idx]
        if arg == ",":
            idx += 1
            continue
        if arg.startswith("-") and len(arg) > 1:
            flag, has_colon, inline = arg.partition(":")
            low = flag.lower()
            if low == "-lp" or "-path".startswith(low) or "-literalpath".startswith(low):
                return inline if has_colon else (args[idx + 1] if idx + 1 < len(args) else None)
            idx += 1
            continue
        return arg
    return None


def compute_next_cwds(
    target_raw: str | None,
    *,
    shell: str,
    cwds: list[Path | None],
    old_cwds: list[Path | None],
    push: bool = False,
) -> list[Path | None] | None:
    if target_raw is None:
        return [Path.home()] if (shell == "bash" and not push) else None
    if target_raw == "-":
        return list(old_cwds)
    if UNKNOWN in target_raw:
        return [None]
    return list(dict.fromkeys(normalize_shell_path(target_raw, shell=shell, cwd=c) for c in cwds))


def extract_subshell_script(name: str, args: list[str]) -> tuple[str, str | None]:
    inner_shell = "powershell" if name in ("pwsh", "powershell") else ("cmd" if name == "cmd" else "bash")
    idx = 0
    while idx < len(args):
        low = args[idx].lower()
        if inner_shell == "bash":
            if low == "-o":
                idx += 2
                continue
            if low.startswith("-") and not low.startswith("--") and "c" in low[1:]:
                return inner_shell, args[idx + 1] if idx + 1 < len(args) else ""
        elif (inner_shell == "powershell" and len(low) >= 2 and "-command".startswith(low)) or (
            inner_shell == "cmd" and low in ("/c", "/k", "//c", "//k")
        ):
            return inner_shell, " ".join(args[idx + 1 :])
        idx += 1
    return inner_shell, None


def merge_cwds(
    cwds: list[Path | None],
    next_cwds: list[Path | None],
    sep: str,
    *,
    max_cwds: int,
) -> list[Path | None] | None:
    if sep == "||":
        return None
    if sep == "&&":
        return next_cwds if len(next_cwds) <= max_cwds else [None]
    combined: list[Path | None] = []
    for old, new in zip(cwds, next_cwds, strict=False):
        for item in ((new,) if (new is not None and new.is_dir()) else (old, new)):
            if item not in combined:
                combined.append(item)
    result = combined or next_cwds
    return result if len(result) <= max_cwds else [None]
