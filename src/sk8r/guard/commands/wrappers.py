"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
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
    "sudo": frozenset({"-u", "--user", "-g", "--group", "-C", "--close-from", "-h", "--host", "-p", "--prompt", "-r", "--role", "-t", "--type", "-D", "--chdir", "-T", "--command-timeout", "-U", "--other-user"}),
    "env": frozenset({"-u", "--unset", "-C", "--chdir"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "ionice": frozenset({"-c", "--class", "-n", "--classdata", "-p", "-P", "-u"}),
    "stdbuf": frozenset({"-i", "--input", "-o", "--output", "-e", "--error"}),
}
_CHDIR_FLAGS = {"sudo": ("-D", "--chdir"), "env": ("-C", "--chdir")}
_TIMEOUT_ARG_FLAGS = frozenset({"-s", "--signal", "-k", "--kill-after"})
_XARGS_ARG_FLAGS = frozenset({"-I", "-n", "--max-args", "-P", "--max-procs", "-d", "--delimiter", "-L", "--max-lines", "-s", "--max-chars", "-a", "--arg-file", "-E", "-e", "-R", "--replace"})
_PS_VALUE_FLAGS = frozenset({"-executionpolicy", "-ep", "-windowstyle", "-w", "-inputformat", "-outputformat", "-configurationname", "-settingsfile", "-file", "-f"})
_BASH_TEXT_CMDS = frozenset({
    "echo", "printf", "grep", "egrep", "fgrep", "rg", "ag", "ack", "git",
    "cat", "head", "tail", "less", "more", "wc", "sort", "uniq", "tr", "cut", "tee",
    "test", "[", "[[", "true", "false", ":", "mkdir", "touch", "ls", "stat", "file",
    "pwd", "dirname", "basename", "realpath", "readlink", "which", "type", "date", "sleep", "wait",
    "set", "shopt", "return", "exit", "break", "continue", "shift",
})
_PS_TEXT_CMDS = frozenset({
    "write-output", "write-host", "write-verbose", "write-debug", "write-warning", "write-error", "write-information", "echo",
    "set-content", "add-content", "out-file", "out-null", "out-string", "select-string", "sls",
    "get-content", "gc", "get-childitem", "gci", "dir", "ls", "get-item", "gi",
    "test-path", "join-path", "split-path", "resolve-path", "select-object", "select", "where-object", "where",
    "format-table", "format-list", "new-item", "ni", "mkdir", "md", "git",
})
_BASH_ARG_DELETE_NAMES = frozenset({"rm", "rmdir", "unlink", "shred", "mv", "remove-item", "move-item", "rename-item"})
_PS_ARG_DELETE_NAMES = _BASH_ARG_DELETE_NAMES | frozenset({"ri", "mi", "rni", "del", "erase", "rd", "ren", "move", "rename"})
_BASH_QUOTED_DELETE_RE = re.compile(r"(?i)(?:^|[\s;&|(`\"'\\/])(rm|rmdir|unlink|shred|mv|remove-item|move-item|rename-item)(?:\s|$|[;&|)\"'])")
_PS_QUOTED_DELETE_RE = re.compile(r"(?i)(?:^|[\s;&|(`\"'\\/])(remove-item|move-item|rename-item|rm|rmdir|mv|ri|mi|rni|del|erase|rd|ren|move|rename)(?:\s|$|[;&|)\"'])")
_FIND_DESTRUCTIVE_RE = re.compile(r"(?i)(?:^|[\s;&|(`\"'\\/])find\s+.*(?:-delete|-exec)")


def extract_subshell_script(name: str, args: list[str]) -> tuple[str, str | None, bool]:
    inner_shell = "powershell" if name in ("pwsh", "powershell") else ("cmd" if name == "cmd" else "bash")
    idx, chdir_seen = 0, False
    while idx < len(args):
        low = args[idx].lower()
        if inner_shell == "bash":
            if low == "-o":
                idx += 2
                continue
            if low.startswith("-") and not low.startswith("--") and "c" in low[1:]:
                return inner_shell, (args[idx + 1] if idx + 1 < len(args) else ""), chdir_seen
        elif inner_shell == "cmd":
            if low in ("/c", "/k", "//c", "//k"):
                return inner_shell, " ".join(args[idx + 1 :]), chdir_seen
        else:
            if low in ("-e", "-ec") or (len(low) >= 4 and "-encodedcommand".startswith(low)):
                return inner_shell, UNKNOWN, chdir_seen
            if low in ("-wd", "-workingdirectory") or (len(low) >= 3 and "-workingdirectory".startswith(low)):
                chdir_seen, idx = True, idx + 2
                continue
            if len(low) >= 2 and "-command".startswith(low):
                return inner_shell, " ".join(args[idx + 1 :]), chdir_seen
            if low in _PS_VALUE_FLAGS:
                idx += 2
                continue
            if not low.startswith("-"):
                return inner_shell, " ".join(args[idx:]), chdir_seen
        idx += 1
    return inner_shell, None, chdir_seen


def _is_chdir_flag(wrapper: str, arg: str) -> bool:
    return any(arg == p or arg.startswith(p + "=") or (len(p) == 2 and arg.startswith(p) and len(arg) > 2) for p in _CHDIR_FLAGS.get(wrapper, ()))


def _split_env_string(
    raw_split: str, rest: list[str], state: CommandState, eval_script_fn: Callable[[str, CommandState, bool], GuardDecision | None] | None
) -> tuple[list[str], GuardDecision | None, bool]:
    if UNKNOWN in raw_split:
        return [], unclear_decision("The command passed to `env -S` contains an unknown value."), False
    parsed = tokenize(raw_split, powershell=False)
    if any(t.operator for t in parsed):
        if eval_script_fn is not None and (issue := eval_script_fn(raw_split, state, False)) is not None:
            return [], issue, False
        return [], unclear_decision("The command passed to `env -S` contains shell operators and is not clear."), False
    return unwrap_command([t.text for t in parsed] + rest, state, eval_script_fn=eval_script_fn)


def unwrap_command(
    words: list[str], state: CommandState, *, eval_script_fn: Callable[[str, CommandState, bool], GuardDecision | None] | None = None
) -> tuple[list[str], GuardDecision | None, bool]:
    idx, chdir_seen = 0, False
    while idx < len(words):
        word = words[idx]
        if (state.shell == "bash" and ASSIGN_RE.match(word)) or (state.shell == "powershell" and word in ("&", ".")):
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
            arg_flags, idx = _WRAPPER_ARG_FLAGS[low], idx + 1
            while idx < len(words):
                cur = words[idx]
                if cur == "--":
                    idx += 1
                    break
                if low == "env" and cur.startswith(("-S", "--split-string=")):
                    raw_split, rest = ((words[idx + 1] if idx + 1 < len(words) else ""), words[idx + 2 :]) if cur == "-S" else ((cur.split("=", 1)[1] if cur.startswith("--split-string=") else cur[2:]), words[idx + 1 :])
                    inner_w, inner_i, inner_ch = _split_env_string(raw_split, rest, state, eval_script_fn)
                    return inner_w, inner_i, chdir_seen or inner_ch
                chdir_seen |= _is_chdir_flag(low, cur)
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
            idx += 1 if idx < len(words) else 0
            continue
        if low == "xargs":
            idx += 1
            while idx < len(words) and words[idx].startswith("-"):
                if words[idx] == "--":
                    idx += 1
                    break
                idx += 2 if words[idx] in _XARGS_ARG_FLAGS else 1
            inner_words, inner_issue, _ = unwrap_command(words[idx:], state, eval_script_fn=eval_script_fn)
            if inner_issue is not None:
                return [], inner_issue, chdir_seen
            if inner_words and (inner := cmd_name(inner_words[0], powershell=False)) in (BASH_DELETE | BASH_MOVE | SHELLS | {"eval", "find"}):
                return [], unclear_decision(f"Targets passed through `xargs {inner}` are not clear."), chdir_seen
            return [], None, chdir_seen
        break
    return words[idx:], None, chdir_seen


def check_unknown_command(name: str, args: list[str], *, powershell: bool) -> GuardDecision | None:
    if name.lower() in (_PS_TEXT_CMDS if powershell else _BASH_TEXT_CMDS) or not args:
        return None
    del_names = _PS_ARG_DELETE_NAMES if powershell else _BASH_ARG_DELETE_NAMES
    pattern = _PS_QUOTED_DELETE_RE if powershell else _BASH_QUOTED_DELETE_RE
    for arg in args:
        if cmd_name(arg, powershell=powershell).lower() in del_names or (
            any(ch in arg for ch in " \t\n;&|()") and (pattern.search(arg) or _FIND_DESTRUCTIVE_RE.search(arg))
        ):
            return unclear_decision(f"The command `{name}` has a delete or move command in its arguments and is not clear.")
    return None
