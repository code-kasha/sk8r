"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High)
Date: 2026-12-26
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from sk8r.guard.commands.token_helpers import norm_ps_dash
from sk8r.guard.commands.tokens import UNKNOWN

_SED_SAFE_SHORT = frozenset("nEr")
_SED_SAFE_LONG = frozenset({"--quiet", "--silent", "--regexp-extended"})
_SED_SAFE_SUB_FLAGS = frozenset("gpiImM0123456789")
_SED_SIMPLE_CMDS = frozenset("pd=q")
GH_COMMANDS = frozenset({"gh", "gh.exe"})
_GH_TEXT_SUBCOMMANDS = frozenset({
    "api", "discussion", "issue", "label", "pr", "project", "release", "run", "search", "workflow",
})
_AWK_CMDS = frozenset({"awk", "gawk", "mawk", "nawk"})
_AWK_FORBIDDEN_WORDS = frozenset({"system", "getline", "close", "fflush", "eval"})
_AWK_REGEX_AFTER = frozenset({"{", "}", ";", "\n", ",", "!", "~", "(", "?", ":"})
_AWK_OTHER_PUNCT = frozenset({")", "[", "]", "+", "-", "*", "%", "^", "=", "&"})


def _scan_sed_regex(expr: str, idx: int) -> int | None:
    if idx >= len(expr) or expr[idx] != "/":
        return None
    idx += 1
    while idx < len(expr):
        if expr[idx] == "\\":
            if idx + 1 >= len(expr):
                return None
            idx += 2
        elif expr[idx] == "/":
            idx += 1
            while idx < len(expr) and expr[idx] in "iI":
                idx += 1
            return idx
        else:
            idx += 1
    return None


def _scan_sed_addr(expr: str, idx: int) -> int | None:
    if idx >= len(expr):
        return None
    if expr[idx] == "/":
        return _scan_sed_regex(expr, idx)
    if expr[idx] == "$":
        return idx + 1
    if expr[idx].isdigit():
        while idx < len(expr) and expr[idx].isdigit():
            idx += 1
        return idx
    return None


def _scan_sed_subst(expr: str, idx: int) -> int | None:
    if idx + 1 >= len(expr):
        return None
    delim = expr[idx + 1]
    if delim.isalnum() or delim in "\\\n\r; ":
        return None
    idx += 2
    for _ in range(2):
        while idx < len(expr):
            if expr[idx] == "\\":
                if idx + 1 >= len(expr):
                    return None
                idx += 2
            elif expr[idx] == delim:
                idx += 1
                break
            else:
                idx += 1
        else:
            return None
    while idx < len(expr) and expr[idx] not in " \t;":
        if expr[idx] not in _SED_SAFE_SUB_FLAGS:
            return None
        idx += 1
    return idx


def _skip_ws(text: str, idx: int, chars: str = " \t") -> int:
    while idx < len(text) and text[idx] in chars:
        idx += 1
    return idx


def _is_safe_sed_expr(expr: str) -> bool:
    if not expr or UNKNOWN in expr or "\n" in expr or "\r" in expr:
        return False
    idx, n, seen = 0, len(expr), False
    while idx < n:
        idx = _skip_ws(expr, idx, " \t;")
        if idx >= n:
            break
        if (nxt := _scan_sed_addr(expr, idx)) is not None:
            idx = _skip_ws(expr, nxt)
            if idx < n and expr[idx] == ",":
                idx = _skip_ws(expr, idx + 1)
                idx += int(idx < n and expr[idx] == "+")
                if (addr2 := _scan_sed_addr(expr, idx)) is None:
                    return False
                idx = addr2
        idx = _skip_ws(expr, idx)
        if idx < n and expr[idx] == "!":
            idx = _skip_ws(expr, idx + 1)
        if idx >= n:
            return False
        if expr[idx] in _SED_SIMPLE_CMDS:
            idx += 1
        elif expr[idx] == "s":
            if (end := _scan_sed_subst(expr, idx)) is None:
                return False
            idx = end
        else:
            return False
        seen = True
        idx = _skip_ws(expr, idx)
        if idx < n and expr[idx] != ";":
            return False
    return seen


def _filter_sed(args: list[str]) -> list[str] | None:
    exprs, positional, idx, stop = [], [], 0, False
    while idx < len(args):
        arg = args[idx]
        if stop or not arg.startswith("-") or arg == "-":
            positional.append(arg)
        elif arg == "--":
            stop = True
        elif arg in ("-e", "--expression"):
            if idx + 1 >= len(args):
                return None
            idx += 1
            exprs.append(args[idx])
        elif arg.startswith("--expression="):
            exprs.append(arg.split("=", 1)[1])
        elif arg.startswith("-e") and len(arg) > 2:
            exprs.append(arg[2:])
        elif not (arg in _SED_SAFE_LONG or (not arg.startswith("--") and set(arg[1:]) <= _SED_SAFE_SHORT)):
            return None
        idx += 1
    if not exprs:
        if not positional:
            return None
        exprs, positional = [positional[0]], positional[1:]
    return positional if all(_is_safe_sed_expr(expr) for expr in exprs) else None


def _scan_awk_regex(prog: str, idx: int) -> int | None:
    idx, in_class = idx + 1, False
    while idx < len(prog):
        ch = prog[idx]
        if ch == "\\":
            if idx + 1 >= len(prog):
                return None
            idx += 2
        elif ch == "[" and not in_class:
            in_class, idx = True, idx + 1
        elif ch == "]" and in_class:
            in_class, idx = False, idx + 1
        elif ch == "/" and not in_class:
            return idx + 1
        else:
            idx += 1
    return None


def _is_safe_awk_prog(prog: str) -> bool:
    if not prog or UNKNOWN in prog:
        return False
    idx, n, allow_regex = 0, len(prog), True
    while idx < n:
        ch = prog[idx]
        if ch in " \t\r":
            idx += 1
        elif ch == "\n":
            allow_regex, idx = True, idx + 1
        elif ch == "#":
            end = prog.find("\n", idx)
            idx = n if end < 0 else end
        elif ch == '"':
            idx += 1
            while idx < n:
                if prog[idx] == "\\":
                    if idx + 1 >= n:
                        return False
                    idx += 2
                elif prog[idx] == '"':
                    idx += 1
                    break
                else:
                    idx += 1
            else:
                return False
            allow_regex = False
        elif ch == "/":
            if allow_regex:
                if (end := _scan_awk_regex(prog, idx)) is None:
                    return False
                idx, allow_regex = end, False
            else:
                idx += 1
        elif ch == "|":
            if idx + 1 < n and prog[idx + 1] == "|":
                idx, allow_regex = idx + 2, True
            else:
                return False
        elif ch in "><@`":
            return False
        elif ch.isalpha() or ch == "_":
            start = idx
            while idx < n and (prog[idx].isalnum() or prog[idx] == "_"):
                idx += 1
            word = prog[start:idx]
            peek = _skip_ws(prog, idx)
            if word in _AWK_FORBIDDEN_WORDS or (peek < n and prog[peek] == "("):
                return False
            allow_regex = word in ("print", "printf", "return")
        elif ch.isdigit() or ch == ".":
            while idx < n and (prog[idx].isdigit() or prog[idx] == "."):
                idx += 1
            allow_regex = False
        elif ch == "$":
            idx, allow_regex = idx + 1, False
        elif ch in _AWK_REGEX_AFTER:
            idx, allow_regex = idx + 1, True
        elif ch in _AWK_OTHER_PUNCT:
            if ch == "&" and idx + 1 < n and prog[idx + 1] == "&":
                idx, allow_regex = idx + 2, True
            else:
                idx, allow_regex = idx + 1, False
        else:
            return False
    return True


def _filter_awk(args: list[str]) -> list[str] | None:
    remaining, positional, idx, stop = [], [], 0, False
    while idx < len(args):
        arg = args[idx]
        if stop or not arg.startswith("-") or arg == "-":
            positional.append(arg)
        elif arg == "--":
            stop = True
        elif arg in ("-F", "--field-separator"):
            if idx + 1 >= len(args):
                return None
            idx += 1
            remaining.append(args[idx])
        elif arg.startswith("--field-separator="):
            remaining.append(arg.split("=", 1)[1])
        elif arg.startswith("-F") and len(arg) > 2:
            remaining.append(arg[2:])
        else:
            return None
        idx += 1
    if not positional or not _is_safe_awk_prog(positional[0]):
        return None
    return remaining + positional[1:]


def _filter_pytest(args: list[str], *, powershell: bool) -> list[str]:
    remaining, idx, stop = [], 0, False
    while idx < len(args):
        arg = args[idx]
        norm = norm_ps_dash(arg) if powershell else arg
        if stop:
            remaining.append(arg)
        elif norm == "--":
            stop = True
        elif norm in ("-k", "-m"):
            idx += 1
        elif not (norm.startswith(("-k", "-m")) and len(norm) > 2):
            remaining.append(arg)
        idx += 1
    return remaining


def filter_safe_text_args(name: str, args: list[str], *, powershell: bool) -> list[str] | None:
    low = name.lower()
    if low == "sed":
        return _filter_sed(args)
    if low in _AWK_CMDS:
        return _filter_awk(args)
    if low in GH_COMMANDS and args[:1] == ["alias"]:
        return [arg.lstrip("!") for arg in args]
    if low in GH_COMMANDS:
        return [] if args[:1] and args[0] in _GH_TEXT_SUBCOMMANDS else None
    if low in ("pytest", "py.test"):
        return _filter_pytest(args, powershell=powershell)
    return None
