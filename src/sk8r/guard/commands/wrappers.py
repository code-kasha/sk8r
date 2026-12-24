"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from collections.abc import Callable

from sk8r.guard.commands.handlers import (
    ASSIGN_RE,
    BASH_DELETE,
    BASH_MOVE,
    SHELLS,
    CommandState,
    cmd_name,
    unclear_decision,
)
from sk8r.guard.commands.tokens import UNKNOWN, tokenize
from sk8r.guard.models import GuardDecision

_WRAPPER_ARG_FLAGS = {
    "sudo": frozenset(
        {
            "-u",
            "--user",
            "-g",
            "--group",
            "-C",
            "--close-from",
            "-h",
            "--host",
            "-p",
            "--prompt",
            "-r",
            "--role",
            "-t",
            "--type",
            "-D",
            "--chdir",
            "-T",
            "--command-timeout",
            "-U",
            "--other-user",
        }
    ),
    "env": frozenset({"-u", "--unset", "-C", "--chdir"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "ionice": frozenset({"-c", "--class", "-n", "--classdata", "-p", "-P", "-u"}),
    "stdbuf": frozenset({"-i", "--input", "-o", "--output", "-e", "--error"}),
}
_TIMEOUT_ARG_FLAGS = frozenset({"-s", "--signal", "-k", "--kill-after"})
_XARGS_ARG_FLAGS = frozenset(
    {
        "-I",
        "-n",
        "--max-args",
        "-P",
        "--max-procs",
        "-d",
        "--delimiter",
        "-L",
        "--max-lines",
        "-s",
        "--max-chars",
        "-a",
        "--arg-file",
        "-E",
        "-e",
        "-R",
        "--replace",
    }
)


def _split_env_string(
    raw_split: str,
    rest: list[str],
    state: CommandState,
    eval_script_fn: Callable[[str, CommandState, bool], GuardDecision | None] | None,
) -> tuple[list[str], GuardDecision | None]:
    if UNKNOWN in raw_split:
        return [], unclear_decision("The command passed to `env -S` contains an unknown value.")
    parsed = tokenize(raw_split, powershell=False)
    if any(t.operator for t in parsed):
        if eval_script_fn is not None:
            issue = eval_script_fn(raw_split, state, False)
            if issue is not None:
                return [], issue
        return [], unclear_decision("The command passed to `env -S` contains shell operators and is not clear.")
    split_words = [t.text for t in parsed]
    return unwrap_command(split_words + rest, state, eval_script_fn=eval_script_fn)


def unwrap_command(
    words: list[str],
    state: CommandState,
    *,
    eval_script_fn: Callable[[str, CommandState, bool], GuardDecision | None] | None = None,
) -> tuple[list[str], GuardDecision | None]:
    idx = 0
    while idx < len(words):
        word = words[idx]
        if state.shell == "bash" and ASSIGN_RE.match(word):
            idx += 1
            continue
        if state.shell == "powershell" and word in ("&", "."):
            idx += 1
            continue
        low = cmd_name(word, powershell=state.shell == "powershell")
        if state.shell == "powershell" and low == "return":
            idx += 1
            continue
        if low in ("command", "nohup", "time", "exec", "builtin"):
            idx += 1
            while idx < len(words) and words[idx].startswith("-"):
                idx += 1
            continue
        if low in _WRAPPER_ARG_FLAGS:
            arg_flags = _WRAPPER_ARG_FLAGS[low]
            idx += 1
            while idx < len(words):
                cur = words[idx]
                if cur == "--":
                    idx += 1
                    break
                if low == "env" and cur.startswith(("-S", "--split-string=")):
                    if cur == "-S":
                        raw_split = words[idx + 1] if idx + 1 < len(words) else ""
                        rest = words[idx + 2 :]
                    elif cur.startswith("--split-string="):
                        raw_split = cur.split("=", 1)[1]
                        rest = words[idx + 1 :]
                    else:
                        raw_split = cur[2:]
                        rest = words[idx + 1 :]
                    return _split_env_string(raw_split, rest, state, eval_script_fn)
                if cur in arg_flags:
                    idx += 2
                elif cur.startswith("-") or (low == "env" and ASSIGN_RE.match(cur)):
                    idx += 1
                else:
                    break
            continue
        if low == "timeout":
            idx += 1
            while idx < len(words) and words[idx].startswith("-"):
                if words[idx] == "--":
                    idx += 1
                    break
                idx += 2 if words[idx] in _TIMEOUT_ARG_FLAGS else 1
            if idx < len(words):
                idx += 1
            continue
        if low == "xargs":
            idx += 1
            while idx < len(words) and words[idx].startswith("-"):
                if words[idx] == "--":
                    idx += 1
                    break
                idx += 2 if words[idx] in _XARGS_ARG_FLAGS else 1
            inner_words, inner_issue = unwrap_command(words[idx:], state, eval_script_fn=eval_script_fn)
            if inner_issue is not None:
                return [], inner_issue
            if inner_words:
                inner = cmd_name(inner_words[0], powershell=False)
                if inner in BASH_DELETE or inner in BASH_MOVE or inner in SHELLS or inner in ("eval", "find"):
                    return [], unclear_decision(f"Targets passed through `xargs {inner}` are not clear.")
            return [], None
        break
    return words[idx:], None
