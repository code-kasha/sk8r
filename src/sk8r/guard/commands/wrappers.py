"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6, Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-27
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
from collections.abc import Callable

from sk8r.guard.commands import git_handler, handlers, ps_handlers, safe_text
from sk8r.guard.commands.targets import unclear_decision
from sk8r.guard.commands.token_helpers import norm_ps_dash
from sk8r.guard.commands.tokens import UNKNOWN, Token, tokenize
from sk8r.guard.models import GuardDecision

WRAPPER_ARG_FLAGS: dict[str, frozenset[str]] = {
    "command": frozenset(),
    "nohup": frozenset(),
    "time": frozenset(),
    "exec": frozenset({"-a"}),
    "builtin": frozenset(),
    "sudo": frozenset({
        "-u", "--user", "-g", "--group", "-C", "--close-from", "-h", "--host",
        "-p", "--prompt", "-r", "--role", "-t", "--type", "-D", "--chdir",
        "-T", "--command-timeout", "-U", "--other-user",
    }),
    "env": frozenset({"-u", "--unset", "-C", "--chdir"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "ionice": frozenset({"-c", "--class", "-n", "--classdata", "-p", "-P", "-u"}),
    "stdbuf": frozenset({"-i", "--input", "-o", "--output", "-e", "--error"}),
}
STDIN_FILES = frozenset({"/dev/stdin", "/dev/fd/0", "/proc/self/fd/0"})
ENV_TEXT_RE = re.compile(r"-[i0v]*S|--split-string(?:=|$)")
_CHDIR_FLAGS = {"sudo": ("-D", "--chdir"), "env": ("-C", "--chdir")}
_CMD_RUN_RE = re.compile(r"//?[ck]")
TIMEOUT_ARG_FLAGS = frozenset({"-s", "--signal", "-k", "--kill-after"})
_START_ARG_FLAGS = frozenset({"/d", "/node", "/affinity", "/machine"})
_PS_VALUE_FLAGS = frozenset({
    "-executionpolicy", "-ep", "-windowstyle", "-w", "-inputformat",
    "-outputformat", "-configurationname", "-settingsfile", "-file", "-f",
})
_BASH_TEXT_CMDS = frozenset({
    "echo", "printf", "grep", "egrep", "fgrep", "rg", "ag", "ack", "git", "cat",
    "head", "tail", "less", "more", "wc", "sort", "uniq", "tr", "cut", "tee",
    "test", "[", "[[", "true", "false", ":", "mkdir", "touch", "ls", "stat", "file",
    "pwd", "dirname", "basename", "realpath", "readlink", "which", "type", "date",
    "sleep", "wait", "set", "shopt", "return", "exit", "break", "continue", "shift",
})
_PS_TEXT_CMDS = frozenset({
    "write-output", "write-host", "write-verbose", "write-debug", "write-warning",
    "write-error", "write-information", "echo", "set-content", "add-content",
    "out-file", "out-null", "out-string", "select-string", "sls", "get-content",
    "gc", "get-childitem", "gci", "dir", "ls", "get-item", "gi", "test-path",
    "join-path", "split-path", "resolve-path", "select-object", "select",
    "where-object", "where", "format-table", "format-list", "new-item", "ni",
    "mkdir", "md", "git", "printf", "rg", "grep", "egrep", "fgrep", "ag", "ack",
})
_BASH_ARG_DELETE_NAMES = handlers.BASH_DELETE | handlers.BASH_MOVE | frozenset({
    "remove-item", "move-item", "rename-item",
})
_PS_ARG_DELETE_NAMES = (
    _BASH_ARG_DELETE_NAMES | ps_handlers.PS_DELETE | ps_handlers.PS_MOVE
    | ps_handlers.PS_RENAME | handlers.CMD_DELETE | handlers.CMD_MOVE
)


def _quoted_delete_re(names: frozenset[str]) -> re.Pattern[str]:
    joined = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(rf"(?i)(?:^|[\s;&|(`\"'\\/])({joined})(?:\s|$|[;&|)\"'])")


_BASH_QUOTED_DELETE_RE = _quoted_delete_re(_BASH_ARG_DELETE_NAMES)
_PS_QUOTED_DELETE_RE = _quoted_delete_re(_PS_ARG_DELETE_NAMES)
_FIND_DESTRUCTIVE_RE = re.compile(r"(?i)(?:^|[\s;&|(`\"'\\/])find\s+.*(?:-delete|-exec)")


def extract_inline_script(name: str, args: list[str], *, powershell: bool) -> str | None:
    if not powershell and name == "eval":
        joined = " ".join(args[1:] if args and args[0] == "--" else args)
        return joined if joined.strip() else None
    if not powershell and name == "trap":
        pos = [] if any(a in ("-p", "-l") for a in args) else [a for a in args if not a.startswith("-")]
        return pos[0] if (pos and pos[0] not in ("", "-")) else None
    if powershell and name in ("iex", "invoke-expression"):
        ps_args = [a for a in args if a != "," and not norm_ps_dash(a).startswith("-")]
        return " ".join(ps_args) if ps_args else None
    return None


def _skip_shell_options(rest: list[str]) -> list[str]:
    while rest and rest[0].startswith(("-", "+")):
        option, *rest = rest
        if option == "--":
            break
        takes = option in ("--rcfile", "--init-file") if option.startswith("--") else option.lower().count("o")
        rest = rest[int(takes) :]
    return rest


def extract_subshell_script(name: str, args: list[str]) -> tuple[str, str | None, bool]:
    inner = "powershell" if name in ("pwsh", "powershell") else ("cmd" if name == "cmd" else "bash")
    idx, chdir_seen = 0, False
    while idx < len(args):
        low = args[idx].lower()
        if inner == "bash":
            if low == "-o":
                idx += 2
                continue
            if low.startswith("-") and not low.startswith("--") and "c" in low[1:]:
                rest = _skip_shell_options(args[idx:])
                return inner, (rest[0] if rest else ""), chdir_seen
        elif inner == "cmd":
            if flag := _CMD_RUN_RE.match(low):
                return inner, " ".join((args[idx][flag.end() :], *args[idx + 1 :])).strip(), chdir_seen
        else:
            ps_low = norm_ps_dash(low)
            if ps_low == "-ec" or (len(ps_low) >= 2 and "-encodedcommand".startswith(ps_low)):
                return inner, UNKNOWN, chdir_seen
            if ps_low in ("-wd", "-workingdirectory") or (len(ps_low) >= 3 and "-workingdirectory".startswith(ps_low)):
                chdir_seen, idx = True, idx + 2
                continue
            if len(ps_low) >= 2 and "-command".startswith(ps_low):
                return inner, " ".join(args[idx + 1 :]), chdir_seen
            if ps_low in _PS_VALUE_FLAGS:
                idx += 2
                continue
            if not ps_low.startswith("-"):
                return inner, " ".join(args[idx:]), chdir_seen
        idx += 1
    return inner, None, chdir_seen


def check_process_input(
    reader: list[Token], source: list[Token]
) -> GuardDecision | None:
    if not reader or not reader[-1].operator or not reader[-1].text.endswith("<"):
        return None
    words = [tok.text for tok in reader if not tok.operator]
    while words:
        wrapper = handlers.cmd_name(words[0], powershell=False)
        if handlers.ASSIGN_RE.match(words[0]):
            words = words[1:]
        elif wrapper == "timeout":
            words = words[_skip_flags(words, 1, TIMEOUT_ARG_FLAGS) + 1 :]
        elif wrapper in WRAPPER_ARG_FLAGS:
            words = words[_skip_flags(words, 1, WRAPPER_ARG_FLAGS[wrapper]) :]
        else:
            break
    if not words:
        return None
    name = handlers.cmd_name(words[0], powershell=False)
    if name in handlers.SHELLS and not _skip_shell_options(words[1:]):
        return unclear_decision(f"The commands that `{name}` reads from another command are not clear.")
    if name in ("source", "."):
        return check_unknown_command(name, [tok.text for tok in source], powershell=False)
    return None


def _skip_flags(words: list[str], idx: int, arg_flags: frozenset[str]) -> int:
    while idx < len(words) and words[idx].startswith("-"):
        if words[idx] == "--":
            return idx + 1
        idx += 2 if words[idx] in arg_flags else 1
    return idx


def _split_env_string(
    raw_split: str, rest: list[str], state: handlers.CommandState,
    eval_script_fn: Callable[[str, handlers.CommandState, bool], GuardDecision | None] | None,
) -> tuple[list[str], GuardDecision | None, bool]:
    if UNKNOWN in raw_split:
        return [], unclear_decision("The command passed to `env -S` contains an unknown value."), False
    parsed = tokenize(raw_split, powershell=False)
    if any(t.operator for t in parsed):
        if eval_script_fn is not None and (issue := eval_script_fn(raw_split, state, False)):
            return [], issue, False
        msg = "The command passed to `env -S` contains shell operators and is not clear."
        return [], unclear_decision(msg), False
    return unwrap_command([t.text for t in parsed] + rest, state, eval_script_fn=eval_script_fn)


def unwrap_command(
    words: list[str], state: handlers.CommandState,
    *, eval_script_fn: Callable[[str, handlers.CommandState, bool], GuardDecision | None] | None = None,
) -> tuple[list[str], GuardDecision | None, bool]:
    idx, chdir_seen = 0, False
    while idx < len(words):
        word = words[idx]
        is_assign = state.shell == "bash" and bool(
            handlers.ASSIGN_RE.match(word) or handlers.COMPOUND_ASSIGN_RE.match(word)
        )
        if is_assign or (state.shell == "powershell" and word in ("&", ".")):
            idx += 1
            continue
        low = handlers.cmd_name(word, powershell=state.shell == "powershell")
        if state.shell == "powershell" and low in ("return", "call"):
            idx += 1
            continue
        if low in WRAPPER_ARG_FLAGS:
            arg_flags, idx = WRAPPER_ARG_FLAGS[low], idx + 1
            while idx < len(words):
                cur = words[idx]
                if cur == "--":
                    idx += 1
                    break
                if low == "env" and (flag := ENV_TEXT_RE.match(cur)):
                    raw_split, rest = cur[flag.end() :], words[idx + 1 :]
                    if flag.end() == len(cur) and not cur.endswith("="):
                        raw_split, rest = (rest[0] if rest else ""), rest[1:]
                    clears = flag.group().endswith("S") and "i" in flag.group()
                    state.prefix += (*words[:idx], *(("-i",) if clears else ()))
                    w, i, ch = _split_env_string(raw_split, rest, state, eval_script_fn)
                    return w, i, chdir_seen or ch
                chdir_seen |= any(
                    cur == p or cur.startswith(p + "=") or (len(p) == 2 and cur.startswith(p) and len(cur) > 2)
                    for p in _CHDIR_FLAGS.get(low, ())
                )
                if cur in arg_flags:
                    idx += 2
                elif cur.startswith("-") or (low == "env" and handlers.ASSIGN_RE.match(cur)):
                    idx += 1
                else:
                    break
            continue
        if low == "timeout":
            idx = _skip_flags(words, idx + 1, TIMEOUT_ARG_FLAGS)
            idx += 1 if idx < len(words) else 0
            continue
        if low == "start":
            idx += 1
            while idx < len(words):
                cur = words[idx].lower()
                if cur == "":
                    idx += 1
                elif cur.startswith("/"):
                    norm = "/" + cur.lstrip("/")
                    chdir_seen |= norm == "/d"
                    idx += 2 if norm in _START_ARG_FLAGS else 1
                else:
                    break
            continue
        if low == "xargs":
            start = handlers.xargs_command_index(words, idx + 1)
            if start is None:
                return [], unclear_decision("The options passed to `xargs` are not clear."), chdir_seen
            inner_words, inner_issue, _ = unwrap_command(words[start:], state, eval_script_fn=eval_script_fn)
            if inner_issue is not None or not inner_words:
                return [], inner_issue, chdir_seen
            if UNKNOWN in inner_words[0]:
                return [], unclear_decision("The command passed to `xargs` is not clear."), chdir_seen
            inner = handlers.cmd_name(inner_words[0], powershell=False)
            args = inner_words[1:]
            if (
                inner in (handlers.BASH_DELETE | handlers.BASH_MOVE | handlers.SHELLS | {"eval", "find"})
                or (inner in git_handler.GIT_COMMANDS and git_handler.is_risky_git(args))
            ):
                return [], unclear_decision(f"Targets passed through `xargs {inner}` are not clear."), chdir_seen
            return [], check_unknown_command(inner, args, powershell=False), chdir_seen
        break
    state.prefix += tuple(words[:idx])
    return words[idx:], None, chdir_seen


def _has_rg_pre(args: list[str]) -> bool:
    for arg in args:
        if arg == "--":
            return False
        low = norm_ps_dash(arg).lower()
        if low == "--pre" or low.startswith("--pre="):
            return True
    return False


def check_unknown_command(name: str, args: list[str], *, powershell: bool) -> GuardDecision | None:
    if name.lower() == "rg" and _has_rg_pre(args):
        return unclear_decision("The preprocessor passed to `rg --pre` is not clear.")
    if name.lower() in (_PS_TEXT_CMDS if powershell else _BASH_TEXT_CMDS) or not args:
        return None
    if name.lower() in safe_text.GH_COMMANDS and args[0].lower() == "alias" and "-" in args:
        return unclear_decision("The nickname that `gh alias` reads from another command is not clear.")
    filtered = safe_text.filter_safe_text_args(name, args, powershell=powershell)
    check_args = args if filtered is None else filtered
    del_names = _PS_ARG_DELETE_NAMES if powershell else _BASH_ARG_DELETE_NAMES
    pattern = _PS_QUOTED_DELETE_RE if powershell else _BASH_QUOTED_DELETE_RE
    for arg in check_args:
        if handlers.cmd_name(arg, powershell=powershell).lower() in del_names or (
            any(ch in arg for ch in " \t\n;&|()")
            and (pattern.search(arg) or _FIND_DESTRUCTIVE_RE.search(arg))
        ):
            return unclear_decision(
                f"The command `{name}` has a delete or move command in its arguments and is not clear.",
                step="Run the delete or move as its own command with a clear path. If the text only mentions one, "
                "ask the user to run the command.",
            )
    return None
