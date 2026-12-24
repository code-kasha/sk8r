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
from collections.abc import Iterable
from pathlib import Path

from sk8r.guard.commands.context import build_protected_context, normalize_shell_path
from sk8r.guard.commands.handlers import (
    _ASSIGN_RE,
    _BASH_DELETE,
    _BASH_MOVE,
    _CMD_DELETE,
    _CMD_MOVE,
    _PS_DELETE,
    _PS_MOVE,
    _PS_RENAME,
    _SHELLS,
    _check_bash_mv,
    _check_find,
    _check_move,
    _check_ps_cmd,
    _check_targets,
    _cmd_name,
    _CommandState,
    _unclear_decision,
    _unwrap_command,
)
from sk8r.guard.commands.tokens import UNKNOWN, VARIABLE, Token, tokenize
from sk8r.guard.models import GuardDecision

_VAR_RE = re.compile(rf"{VARIABLE}([^{VARIABLE}]+){VARIABLE}")
_STMT_SEPS = frozenset({";", "\n", "&&", "||", "|", "&", "{", "}", "(", ")"})


def _initial_env(cwd: Path, project_root: Path | None, *, powershell: bool) -> dict[str, tuple[str, ...]]:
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
        return ps_env
    return {k: (v,) for k, v in raw.items()}


def _expand(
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
        if len(results) > 64:
            return (UNKNOWN,)
        pos = match.end()
    tail = text[pos:]
    return tuple(prefix + tail for prefix in results)


def _check_subshell_command(name: str, args: list[str], state: _CommandState) -> GuardDecision | None:
    if state.depth >= 4:
        return _unclear_decision("Nested shell command is too deep to verify.")
    inner_shell = "powershell" if name in ("pwsh", "powershell") else ("cmd" if name == "cmd" else "bash")
    script: str | None = None
    idx = 0
    while idx < len(args):
        low = args[idx].lower()
        if (inner_shell == "bash" and low in ("-c", "-lc", "-xc")) or (
            inner_shell == "powershell" and low in ("-c", "-command")
        ):
            script = args[idx + 1] if idx + 1 < len(args) else ""
            break
        if inner_shell == "cmd" and low in ("/c", "/k"):
            script = " ".join(args[idx + 1 :])
            break
        idx += 1
    if script is None:
        return None
    if UNKNOWN in script:
        return _unclear_decision(f"The command passed to `{name}` contains an unknown value.")
    sub = _CommandState(
        shell="powershell" if inner_shell == "cmd" else inner_shell,
        ctx=state.ctx,
        cwds=list(state.cwds),
        env=dict(state.env),
        depth=state.depth + 1,
    )
    return _eval_script(script, sub, cmd_mode=inner_shell == "cmd")


def _update_cwd(target_raw: str | None, sep: str, state: _CommandState) -> None:
    if target_raw is None:
        if state.shell == "bash":
            state.cwds = [Path.home()]
        return
    if target_raw == "-" or UNKNOWN in target_raw:
        next_cwds: list[Path | None] = [None]
    else:
        next_cwds = []
        for cwd in state.cwds:
            resolved = normalize_shell_path(target_raw, shell=state.shell, cwd=cwd)
            if resolved not in next_cwds:
                next_cwds.append(resolved)
    if sep == "&&":
        state.cwds = next_cwds
    elif sep == "||":
        return
    else:
        combined: list[Path | None] = []
        for old, new in zip(state.cwds, next_cwds, strict=False):
            if new is not None and new.is_dir():
                if new not in combined:
                    combined.append(new)
            else:
                for item in (old, new):
                    if item not in combined:
                        combined.append(item)
        state.cwds = combined or next_cwds


def _eval_statement(
    tokens: list[Token],
    sep: str,
    state: _CommandState,
    *,
    piped: bool,
    cmd_mode: bool,
) -> GuardDecision | None:
    powershell = state.shell == "powershell"
    for tok in tokens:
        for nested in tok.nested:
            sub = _CommandState(state.shell, state.ctx, list(state.cwds), dict(state.env), state.depth + 1)
            issue = _eval_script(nested, sub, cmd_mode=False)
            if issue is not None:
                return issue
    words = [tok.text for tok in tokens if not tok.operator]
    if not words:
        return None
    if not powershell and len(words) == 1 and (match := _ASSIGN_RE.match(words[0])):
        state.env[match.group(1)] = _expand(match.group(2), state.env, state.cwds, powershell=False)
        return None
    if powershell and len(words) >= 3 and words[0].startswith(VARIABLE) and words[1] == "=":
        var_name = words[0].strip(VARIABLE).lower()
        expanded: list[str] = []
        for val_tok in words[2:]:
            expanded.extend(_expand(val_tok, state.env, state.cwds, powershell=True))
        state.env[var_name] = tuple(expanded)
        return None

    expanded_words: list[str] = []
    for word in words:
        expanded_words.extend(_expand(word, state.env, state.cwds, powershell=powershell))
    cmd_words, wrap_issue = _unwrap_command(expanded_words, state)
    if wrap_issue is not None or not cmd_words:
        return wrap_issue

    name = _cmd_name(cmd_words[0], powershell=powershell or cmd_mode)
    args = cmd_words[1:]
    if name in ("cd", "chdir", "set-location", "sl", "pushd"):
        target = next((a for a in args if not a.startswith("-")), None)
        _update_cwd(target, sep, state)
        return None
    if name in _SHELLS:
        return _check_subshell_command(name, args, state)
    if cmd_mode:
        operands = [a for a in args if not a.startswith("/")]
        if name in _CMD_DELETE:
            return _check_targets(operands, state)
        if name in _CMD_MOVE:
            return _check_move(operands[:-1], operands[-1] if len(operands) >= 2 else None, state)
        return None
    if powershell:
        if name in _PS_DELETE or name in _PS_MOVE or name in _PS_RENAME:
            return _check_ps_cmd(name, args, state, piped=piped)
        return None
    if name in _BASH_DELETE:
        operands, stop = [], False
        for arg in args:
            if not stop and arg == "--":
                stop = True
            elif not stop and arg.startswith("-") and len(arg) > 1:
                continue
            else:
                operands.append(arg)
        return _check_targets(operands, state)
    if name in _BASH_MOVE:
        return _check_bash_mv(args, state)
    if name == "find":
        return _check_find(args, state)
    return None


def _eval_script(script: str, state: _CommandState, *, cmd_mode: bool) -> GuardDecision | None:
    powershell = state.shell == "powershell"
    tokens = tokenize(script, powershell=powershell)
    idx, piped = 0, False
    while idx < len(tokens):
        if tokens[idx].operator:
            piped = tokens[idx].text == "|"
            idx += 1
            continue
        if not powershell and tokens[idx].text == "for" and idx + 3 < len(tokens) and tokens[idx + 2].text == "in":
            var_name = tokens[idx + 1].text
            idx += 3
            vals: list[str] = []
            while idx < len(tokens) and not tokens[idx].operator:
                vals.extend(_expand(tokens[idx].text, state.env, state.cwds, powershell=False))
                idx += 1
            state.env[var_name] = tuple(vals) or (UNKNOWN,)
            continue
        if powershell and tokens[idx].text.lower() == "foreach" and idx + 1 < len(tokens) and tokens[idx + 1].text == "(":
            idx += 2
            var_name = tokens[idx].text.strip(VARIABLE).lower() if idx < len(tokens) else ""
            idx += 1
            if idx < len(tokens) and tokens[idx].text.lower() == "in":
                idx += 1
            vals = []
            while idx < len(tokens) and tokens[idx].text != ")":
                if not tokens[idx].operator:
                    vals.extend(_expand(tokens[idx].text, state.env, state.cwds, powershell=True))
                idx += 1
            if var_name:
                state.env[var_name] = tuple(vals) or (UNKNOWN,)
            idx += 1
            continue
        stmt: list[Token] = []
        while idx < len(tokens) and not (tokens[idx].operator and tokens[idx].text in _STMT_SEPS):
            if not (powershell and tokens[idx].operator and tokens[idx].text == ","):
                stmt.append(tokens[idx])
            idx += 1
        sep = tokens[idx].text if idx < len(tokens) else ""
        if stmt and stmt[0].text in ("do", "done", "then", "else", "fi"):
            stmt = stmt[1:]
        if stmt:
            issue = _eval_statement(stmt, sep, state, piped=piped, cmd_mode=cmd_mode)
            if issue is not None:
                return issue
        piped = sep == "|"
        if idx < len(tokens):
            idx += 1
    return None


def check_command(
    command: str,
    *,
    shell: str,
    cwd: Path,
    project_root: Path | None = None,
    protected_files: Iterable[str] = (),
) -> GuardDecision:
    if not isinstance(command, str) or not command.strip():
        return GuardDecision(allowed=True, code="ok", reason="No command to check.")
    norm_shell = "powershell" if shell.lower() in ("powershell", "pwsh") else "bash"
    try:
        ctx = build_protected_context(cwd, project_root=project_root, protected_files=protected_files)
        resolved_cwd = cwd.resolve(strict=False)
        state = _CommandState(
            shell=norm_shell,
            ctx=ctx,
            cwds=[resolved_cwd],
            env=_initial_env(resolved_cwd, ctx.project_root, powershell=norm_shell == "powershell"),
        )
        issue = _eval_script(command, state, cmd_mode=False)
    except (OSError, ValueError, RuntimeError, RecursionError):
        return _unclear_decision("Could not safely read this command.")
    if issue is not None:
        return issue
    return GuardDecision(allowed=True, code="ok", reason="Command check passed.")
