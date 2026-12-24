"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from sk8r.guard.commands.context import build_protected_context
from sk8r.guard.commands.expand import (
    compute_next_cwds,
    expand_braces,
    expand_vars,
    extract_ps_cd_target,
    extract_subshell_script,
    find_matching_paren,
    initial_env,
    is_ps_literal_list,
)
from sk8r.guard.commands.handlers import (
    ASSIGN_RE,
    BASH_DELETE,
    BASH_MOVE,
    CMD_DELETE,
    CMD_MOVE,
    MAX_CWDS,
    MAX_DIR_STACK,
    SHELLS,
    CommandState,
    check_bash_mv,
    check_find,
    check_move,
    check_targets,
    cmd_name,
    unclear_decision,
    unwrap_command,
)
from sk8r.guard.commands.ps_handlers import PS_DELETE, PS_MOVE, PS_RENAME, check_ps_cmd
from sk8r.guard.commands.tokens import UNKNOWN, VARIABLE, Token, tokenize
from sk8r.guard.models import GuardDecision

_BASH_STMT_SEPS = frozenset({";", "\n", "&&", "||", "|", "&", "{", "}", "(", ")"})
_PS_STMT_SEPS = frozenset({";", "\n", "&&", "||", "|", "&", "{", "}"})
_BASH_PREFIX_KEYWORDS = frozenset(
    {"if", "elif", "while", "until", "then", "else", "do", "done", "fi", "!", "time", "coproc"}
)
_PS_PREFIX_KEYWORDS = frozenset({"else", "try", "catch", "finally"})
_PS_COND_KEYWORDS = frozenset({"if", "elseif", "while", "switch"})
MAX_COMMAND_CHARS = 65_536


def _clone_state(state: CommandState, *, shell: str | None = None) -> CommandState:
    return CommandState(
        shell=state.shell if shell is None else shell,
        ctx=state.ctx,
        cwds=list(state.cwds),
        env=dict(state.env),
        old_cwds=list(state.old_cwds),
        dir_stack=list(state.dir_stack),
        depth=state.depth + 1,
        budget=state.budget,
    )


def _eval_ps_group(inner: list[Token], state: CommandState) -> tuple[list[str], GuardDecision | None]:
    if is_ps_literal_list(inner):
        values: list[str] = []
        for tok in inner:
            if not tok.operator:
                values.extend(expand_vars(tok.text, state.env, state.cwds, powershell=True))
        return values, None
    return [UNKNOWN], _eval_tokens(inner, _clone_state(state, shell="powershell"), cmd_mode=False)


def _check_subshell(name: str, args: list[str], state: CommandState) -> GuardDecision | None:
    if state.depth >= 4:
        return unclear_decision("Nested shell command is too deep to verify.")
    inner_shell, script = extract_subshell_script(name, args)
    if script is None:
        return None
    safe_script = script.replace(UNKNOWN, "$__sk8r_unknown__")
    sub = _clone_state(state, shell="powershell" if inner_shell == "cmd" else inner_shell)
    return _eval_script(safe_script, sub, cmd_mode=inner_shell == "cmd")


def _update_cwd(target_raw: str | None, sep: str, state: CommandState, *, push: bool = False) -> None:
    prev = list(state.cwds)
    next_cwds = compute_next_cwds(
        target_raw, shell=state.shell, cwds=state.cwds, old_cwds=state.old_cwds, push=push
    )
    if next_cwds is None:
        return
    if push and len(state.dir_stack) < MAX_DIR_STACK:
        state.dir_stack.append(prev)
    if sep == "&&":
        state.old_cwds, state.cwds = prev, (next_cwds if len(next_cwds) <= MAX_CWDS else [None])
    elif sep != "||":
        combined: list[Path | None] = []
        for old, new in zip(state.cwds, next_cwds, strict=False):
            for item in ((new,) if (new is not None and new.is_dir()) else (old, new)):
                if item not in combined:
                    combined.append(item)
        result = combined or next_cwds
        state.old_cwds, state.cwds = prev, (result if len(result) <= MAX_CWDS else [None])


def _eval_nested(script: str, state: CommandState) -> GuardDecision | None:
    if state.depth >= 4:
        return unclear_decision("Nested shell command is too deep to verify.")
    return _eval_script(script, _clone_state(state), cmd_mode=False)


def _eval_ps_assign(tokens: list[Token], sep: str, state: CommandState, *, piped: bool) -> tuple[bool, GuardDecision | None]:
    if len(tokens) >= 3 and not tokens[1].operator and tokens[1].text == "=":
        var_name, rhs = tokens[0].text.strip(VARIABLE).lower(), tokens[2:]
        if is_ps_literal_list(rhs):
            vals = [v for t in rhs if not t.operator for v in expand_vars(t.text, state.env, state.cwds, powershell=True)]
            state.env[var_name] = tuple(vals)
            return True, None
        if len(rhs) >= 2 and rhs[0].operator and rhs[0].text in ("(", "@(") and rhs[-1].operator and rhs[-1].text == ")":
            vals, issue = _eval_ps_group(rhs[1:-1], state)
            state.env[var_name] = tuple(vals)
            return True, issue
        state.env[var_name] = (UNKNOWN,)
        return True, _eval_statement(rhs, sep, state, piped=piped, cmd_mode=False)
    if "=" in tokens[0].text and not tokens[0].quoted:
        left, right = tokens[0].text.split("=", 1)
        state.env[left.strip(VARIABLE).lower()] = expand_vars(right, state.env, state.cwds, powershell=True)
        return True, None
    return False, None


def _expand_stmt(tokens: list[Token], state: CommandState) -> tuple[list[str], GuardDecision | None]:
    powershell = state.shell == "powershell"
    words: list[str] = []
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if powershell and tok.operator and tok.text in ("(", "@("):
            end = find_matching_paren(tokens, idx)
            vals, issue = _eval_ps_group(tokens[idx + 1 : end], state)
            if issue is not None:
                return [], issue
            words.extend(vals)
            idx = end + 1 + (1 if end + 1 < len(tokens) and not tokens[end + 1].operator and tokens[end + 1].text.startswith(".") else 0)
            continue
        if powershell and tok.operator and tok.text == ",":
            words.append(",")
        elif tok.operator:
            if tok.text.endswith((">", "<", ">|", ">&", "<&")) and idx + 1 < len(tokens) and not tokens[idx + 1].operator:
                idx += 1
        elif not tok.operator:
            var_vals = expand_vars(tok.text, state.env, state.cwds, powershell=powershell)
            if not powershell and tok.has_brace:
                for item in var_vals:
                    words.extend(expand_braces(item))
            else:
                words.extend(var_vals)
        idx += 1
    return words, None


def _dispatch_command(name: str, args: list[str], sep: str, state: CommandState, *, piped: bool, cmd_mode: bool) -> GuardDecision | None:
    powershell = state.shell == "powershell"
    if name in ("cd", "chdir", "set-location", "sl", "pushd", "push-location"):
        target = extract_ps_cd_target(args) if powershell else next((a for a in args if a == "-" or not a.startswith("-")), None)
        _update_cwd(target, sep, state, push=name in ("pushd", "push-location"))
        return None
    if name in ("popd", "pop-location"):
        if state.dir_stack and sep != "||":
            state.old_cwds, state.cwds = list(state.cwds), state.dir_stack.pop()
        return None
    if not powershell and name == "eval":
        joined = " ".join(args[1:] if args and args[0] == "--" else args)
        return unclear_decision("The command passed to `eval` contains an unknown value.") if UNKNOWN in joined else (_eval_nested(joined, state) if joined.strip() else None)
    if powershell and name in ("iex", "invoke-expression"):
        ps_args = [a for a in args if a != "," and not a.startswith("-")]
        if not ps_args:
            return unclear_decision("The command passed to `Invoke-Expression` is not clear.") if piped else None
        joined = " ".join(ps_args)
        return unclear_decision("The command passed to `Invoke-Expression` contains an unknown value.") if UNKNOWN in joined else _eval_nested(joined, state)
    if name in SHELLS:
        return _check_subshell(name, args, state)
    if cmd_mode:
        operands = [a for a in args if not a.startswith("/")]
        return check_targets(operands, state) if name in CMD_DELETE else (check_move(operands[:-1], operands[-1] if len(operands) >= 2 else None, state) if name in CMD_MOVE else None)
    if powershell:
        return check_ps_cmd(name, args, state, piped=piped) if name in (PS_DELETE | PS_MOVE | PS_RENAME) else None
    if name in BASH_DELETE:
        operands, stop = [], False
        for arg in args:
            if not stop and arg == "--":
                stop = True
            elif stop or not (arg.startswith("-") and len(arg) > 1):
                operands.append(arg)
        return check_targets(operands, state)
    return check_bash_mv(args, state) if name in BASH_MOVE else (check_find(args, state) if name == "find" else None)


def _eval_statement(tokens: list[Token], sep: str, state: CommandState, *, piped: bool, cmd_mode: bool) -> GuardDecision | None:
    powershell = state.shell == "powershell"
    for tok in tokens:
        for nested in tok.nested:
            if (issue := _eval_nested(nested, state)) is not None:
                return issue
    if powershell and tokens and not tokens[0].operator and tokens[0].text.startswith(VARIABLE):
        handled, issue = _eval_ps_assign(tokens, sep, state, piped=piped)
        if handled:
            return issue
    expanded_words, exp_issue = _expand_stmt(tokens, state)
    if exp_issue is not None or not expanded_words:
        return exp_issue
    if not powershell and len(expanded_words) == 1 and (match := ASSIGN_RE.match(expanded_words[0])):
        state.env[match.group(1)] = (match.group(2),)
        return None
    cmd_words, wrap_issue = unwrap_command(expanded_words, state)
    if wrap_issue is not None or not cmd_words:
        return wrap_issue
    if state.depth > 0 and UNKNOWN in cmd_words[0]:
        return unclear_decision("The nested command to execute contains an unknown value.")
    return _dispatch_command(cmd_name(cmd_words[0], powershell=powershell or cmd_mode), cmd_words[1:], sep, state, piped=piped, cmd_mode=cmd_mode)


def _eval_tokens(tokens: list[Token], state: CommandState, *, cmd_mode: bool) -> GuardDecision | None:
    powershell = state.shell == "powershell"
    seps = _PS_STMT_SEPS if powershell else _BASH_STMT_SEPS
    prefixes = _PS_PREFIX_KEYWORDS if powershell else _BASH_PREFIX_KEYWORDS
    idx, piped = 0, False
    while idx < len(tokens):
        if tokens[idx].operator:
            if not powershell and tokens[idx].text == "(":
                end = find_matching_paren(tokens, idx)
                if (issue := _eval_tokens(tokens[idx + 1 : end], _clone_state(state), cmd_mode=cmd_mode)) is not None:
                    return issue
                idx, piped = end + 1, False
                continue
            piped, idx = tokens[idx].text == "|", idx + 1
            continue
        if not powershell and tokens[idx].text == "for" and idx + 3 < len(tokens) and tokens[idx + 2].text == "in":
            var_name, idx, vals = tokens[idx + 1].text, idx + 3, []
            while idx < len(tokens) and not tokens[idx].operator:
                vals.extend(expand_vars(tokens[idx].text, state.env, state.cwds, powershell=False))
                idx += 1
            state.env[var_name] = tuple(vals) or (UNKNOWN,)
            continue
        if powershell and tokens[idx].text.lower() == "foreach" and idx + 1 < len(tokens) and tokens[idx + 1].text == "(":
            end = find_matching_paren(tokens, idx + 1)
            inner = tokens[idx + 2 : end]
            var_name = inner[0].text.strip(VARIABLE).lower() if inner else ""
            in_idx = next((i for i, t in enumerate(inner) if not t.operator and t.text.lower() == "in"), -1)
            vals, issue = _eval_ps_group(inner[in_idx + 1 :] if in_idx >= 0 else [], state)
            if issue is not None:
                return issue
            if var_name:
                state.env[var_name] = tuple(vals) or (UNKNOWN,)
            idx = end + 1
            continue
        if powershell and tokens[idx].text.lower() in _PS_COND_KEYWORDS and idx + 1 < len(tokens) and tokens[idx + 1].text == "(":
            end = find_matching_paren(tokens, idx + 1)
            if (issue := _eval_ps_group(tokens[idx + 2 : end], state)[1]) is not None:
                return issue
            idx = end + 1
            continue
        stmt, paren_depth = [], 0
        while idx < len(tokens):
            tok = tokens[idx]
            if powershell and tok.operator and tok.text in ("(", "@("):
                paren_depth += 1
            elif powershell and tok.operator and tok.text == ")" and paren_depth > 0:
                paren_depth -= 1
            elif paren_depth == 0 and tok.operator and tok.text in seps:
                break
            stmt.append(tok)
            idx += 1
        sep = tokens[idx].text if idx < len(tokens) else ""
        while stmt and not stmt[0].operator and (stmt[0].text.lower() if powershell else stmt[0].text) in prefixes:
            stmt = stmt[1:]
        if stmt:
            pending_or_cwds: list[Path | None] | None = None
            if sep == "||" and not stmt[0].operator and cmd_name(stmt[0].text, powershell=powershell) in ("cd", "chdir", "set-location", "sl", "pushd", "push-location"):
                words_preview, _ = _expand_stmt(stmt, state)
                target = extract_ps_cd_target(words_preview[1:]) if powershell else next((a for a in words_preview[1:] if a == "-" or not a.startswith("-")), None)
                pending_or_cwds = compute_next_cwds(target, shell=state.shell, cwds=state.cwds, old_cwds=state.old_cwds, push=cmd_name(stmt[0].text, powershell=powershell) in ("pushd", "push-location"))
            if (issue := _eval_statement(stmt, sep, state, piped=piped, cmd_mode=cmd_mode)) is not None:
                return issue
            if pending_or_cwds is not None and idx + 1 < len(tokens):
                next_idx = idx + 1
                next_tok = tokens[next_idx]
                if not next_tok.operator and next_tok.text.lower() in ("exit", "return", "break"):
                    state.old_cwds = list(state.cwds)
                    state.cwds = pending_or_cwds if len(pending_or_cwds) <= MAX_CWDS else [None]
        piped, idx = sep == "|", idx + (1 if idx < len(tokens) else 0)
    return None


def _eval_script(script: str, state: CommandState, *, cmd_mode: bool) -> GuardDecision | None:
    return _eval_tokens(tokenize(script, powershell=state.shell == "powershell"), state, cmd_mode=cmd_mode)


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
    if len(command) > MAX_COMMAND_CHARS:
        return unclear_decision("The command is too long to check safely.")
    if not isinstance(shell, str) or not isinstance(cwd, (Path, str)):
        return unclear_decision("Could not safely read this command.")
    if project_root is not None and not isinstance(project_root, (Path, str)):
        return unclear_decision("Could not safely read this command.")
    norm_shell = "powershell" if shell.lower() in ("powershell", "pwsh") else "bash"
    try:
        cwd_path = Path(cwd)
        root_path = Path(project_root) if project_root is not None else None
        ctx = build_protected_context(cwd_path, project_root=root_path, protected_files=protected_files)
        resolved_cwd = cwd_path.resolve(strict=False)
        state = CommandState(
            shell=norm_shell,
            ctx=ctx,
            cwds=[resolved_cwd],
            env=initial_env(resolved_cwd, ctx.project_root, powershell=norm_shell == "powershell"),
        )
        issue = _eval_script(command, state, cmd_mode=False)
    except (OSError, ValueError, TypeError, RuntimeError, RecursionError):
        return unclear_decision("Could not safely read this command.")
    return issue if issue is not None else GuardDecision(allowed=True, code="ok", reason="Command check passed.")
