"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), GPT-6.3 Astra, Claude Opus 5.6, GPT-6.2 Sol, Claude Sonnet 5.6, DeepSeek V4.1 Flash
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re

from sk8r.guard.commands import (
    cmd_parse,
    collect,
    find_handler,
    git_handler,
    handlers,
    ps_handlers,
    statements,
    wrappers,
)
from sk8r.guard.commands.tokens import UNKNOWN, VARIABLE, Token, tokenize

_REAL_CMD_RE = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._-]*$")
_BASH_DIRECT_RISK = handlers.BASH_DELETE | handlers.BASH_MOVE | frozenset({"eval", "trap"})
_PS_DIRECT_RISK = (
    ps_handlers.PS_DELETE
    | ps_handlers.PS_MOVE
    | ps_handlers.PS_RENAME
    | frozenset({"iex", "invoke-expression"})
)
_CMD_DIRECT_RISK = handlers.CMD_DELETE | handlers.CMD_MOVE | handlers.BASH_DELETE | handlers.BASH_MOVE


def _assign_is_risky(val: str, direct: frozenset[str]) -> bool:
    if handlers.cmd_name(val, powershell=False).lower() in (direct | handlers.SHELLS):
        return True
    return wrappers.check_unknown_command("__assign__", [val], powershell=False) is not None


def _shell_arg_is_risky(
    name: str, args: list[str], *, piped: bool, has_stdin: bool, depth: int
) -> bool:
    inner, script, _ = wrappers.extract_subshell_script(name, args)
    if script is None:
        return piped or has_stdin or bool(wrappers.STDIN_FILES & set(args))
    if script == UNKNOWN or depth >= 4:
        return True
    return _has_risk(script, inner, flag_unknown_cmd=True, depth=depth + 1)


def _skip_wrapper_flags(words: list[str], idx: int, name: str) -> int:
    arg_flags = wrappers.WRAPPER_ARG_FLAGS[name]
    idx += 1
    while idx < len(words):
        cur = words[idx]
        if cur == "--":
            return idx + 1
        if cur in arg_flags:
            idx += 2
        elif cur.startswith("-") or (name == "env" and handlers.ASSIGN_RE.match(cur)):
            idx += 1
        else:
            break
    return idx


def _skip_timeout_flags(words: list[str], idx: int) -> int:
    idx += 1
    while idx < len(words) and words[idx].startswith("-"):
        if words[idx] == "--":
            idx += 1
            break
        idx += 2 if words[idx] in wrappers.TIMEOUT_ARG_FLAGS else 1
    return idx + (1 if idx < len(words) else 0)


def _skip_start_flags(words: list[str], idx: int) -> int:
    idx += 1
    while idx < len(words):
        cur = words[idx].lower()
        if cur == "":
            idx += 1
        elif cur.startswith("/"):
            norm = "/" + cur.lstrip("/")
            idx += 2 if norm in ("/d", "/node", "/affinity", "/machine") else 1
        else:
            break
    return idx


def _scan_tokens(tokens: list[Token], *, shell: str, flag_unknown_cmd: bool, depth: int) -> bool:
    if depth >= 4:
        return True
    ps = shell == "powershell"
    cmd_mode = shell == "cmd"
    direct = _CMD_DIRECT_RISK if cmd_mode else (_PS_DIRECT_RISK if ps else _BASH_DIRECT_RISK)
    for tok in tokens:
        for nested in tok.nested:
            if _scan_tokens(tokenize(nested, powershell=ps), shell=shell, flag_unknown_cmd=flag_unknown_cmd, depth=depth + 1):
                return True
    prev_cmd: list[Token] = []
    piped = False
    for item in statements.iter_statements(tokens, powershell=ps or cmd_mode, cmd_mode=cmd_mode):
        if item.kind == "subshell":
            if not ps and not cmd_mode and prev_cmd and wrappers.check_process_input(prev_cmd, item.tokens) is not None:
                return True
            if _scan_tokens(item.tokens, shell=shell, flag_unknown_cmd=flag_unknown_cmd, depth=depth + 1):
                return True
            prev_cmd, piped = [], False
            continue
        if item.kind == "op":
            piped, prev_cmd = item.sep in ("|", "|&"), []
            continue
        prev_cmd = item.tokens if item.kind == "cmd" else []
        was_piped, piped = piped, item.sep in ("|", "|&")
        if item.kind != "cmd" or not item.tokens:
            continue
        stmt_tokens = cmd_parse.strip_cmd_control(item.tokens) if cmd_mode else item.tokens
        if not stmt_tokens:
            continue
        has_stdin = any(t.operator and t.text in ("<", "<<", "<<<") for t in stmt_tokens)
        words = [t.text for t in stmt_tokens if not t.operator]
        idx = 0
        while idx < len(words):
            word = words[idx]
            if not ps and not cmd_mode and (handlers.ASSIGN_RE.match(word) or handlers.COMPOUND_ASSIGN_RE.match(word)):
                if (m := handlers.ASSIGN_RE.match(word)) and _assign_is_risky(m.group(2), direct):
                    return True
                idx += 1
                continue
            if ps and word in ("&", "."):
                idx += 1
                continue
            if flag_unknown_cmd and (VARIABLE in word or UNKNOWN in word):
                return True
            name = handlers.cmd_name(word, powershell=ps or cmd_mode).lower()
            rest = words[idx + 1 :]
            if (ps or cmd_mode) and name in ("return", "call"):
                idx += 1
                continue
            if not ps and not cmd_mode and name in collect.BASH_ASSIGN_BUILTINS:
                if any(
                    _assign_is_risky(m.group(2), direct)
                    for arg in rest
                    if not arg.startswith("-") and (m := handlers.ASSIGN_RE.match(arg))
                ):
                    return True
                break
            if name in direct:
                return True
            if name in git_handler.GIT_COMMANDS:
                if git_handler.is_risky_git(rest):
                    return True
                break
            if name in handlers.SHELLS:
                if _shell_arg_is_risky(name, rest, piped=was_piped, has_stdin=has_stdin, depth=depth):
                    return True
                break
            if not ps and not cmd_mode and name == "find":
                if find_handler.FIND_ACTIONS & set(rest):
                    return True
                break
            if not ps and not cmd_mode and name == "xargs":
                return True
            if not ps and not cmd_mode and name in ("source", ".") and (
                has_stdin or bool(wrappers.STDIN_FILES & set(rest))
            ):
                return True
            if name in wrappers.WRAPPER_ARG_FLAGS:
                if name == "env" and any(wrappers.ENV_TEXT_RE.match(a) for a in rest):
                    return True
                idx = _skip_wrapper_flags(words, idx, name)
                continue
            if name == "timeout":
                idx = _skip_timeout_flags(words, idx)
                continue
            if name == "start":
                idx = _skip_start_flags(words, idx)
                continue
            if (
                not cmd_mode
                and _REAL_CMD_RE.match(name)
                and (ps or name == "rg" or name not in wrappers._PS_TEXT_CMDS)
                and wrappers.check_unknown_command(name, rest, powershell=ps) is not None
            ):
                return True
            first_tok = next((t for t in stmt_tokens if not t.operator), None)
            if (
                first_tok is not None
                and first_tok.nested
                and wrappers.check_unknown_command("$(...)", list(first_tok.nested), powershell=ps) is not None
            ):
                return True
            break
    return False


def _has_risk(command: str, shell: str, *, flag_unknown_cmd: bool, depth: int) -> bool:
    toks = cmd_parse.tokenize_cmd(command) if shell == "cmd" else tokenize(command, powershell=shell == "powershell")
    return _scan_tokens(toks, shell=shell, flag_unknown_cmd=flag_unknown_cmd, depth=depth)


def has_risky_command(command: str, *, shell: str) -> bool:
    if not isinstance(command, str) or not command.strip():
        return False
    low = shell.lower()
    norm = "cmd" if low in ("cmd", "cmd.exe") else ("powershell" if low in ("powershell", "pwsh") else "bash")
    try:
        return _has_risk(command, norm, flag_unknown_cmd=False, depth=0)
    except (OSError, ValueError, TypeError, RuntimeError, RecursionError):
        return True
