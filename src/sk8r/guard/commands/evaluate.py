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
from sk8r.guard.commands.expand import expand_braces, expand_vars, find_matching_paren, initial_env
from sk8r.guard.commands.find_handler import check_find
from sk8r.guard.commands.flow import (
    clone_state,
    compute_next_cwds,
    expand_stmt,
    extract_cd_target,
    extract_subshell_script,
    handle_bash_assign_builtin,
    is_safe_eval_nested,
    merge_cwds,
    merge_uncertain,
    or_branch_exits,
    record_created_dirs,
    try_safe_mktemp_assign,
    update_cwd,
)
from sk8r.guard.commands.handlers import (
    ASSIGN_RE,
    BASH_DELETE,
    BASH_MOVE,
    CMD_DELETE,
    CMD_MOVE,
    COMPOUND_ASSIGN_RE,
    MAX_CWDS,
    SHELLS,
    CommandState,
    check_bash_mv,
    check_move,
    check_targets,
    cmd_name,
    unclear_decision,
)
from sk8r.guard.commands.ps_handlers import (
    PS_DELETE,
    PS_MOVE,
    PS_RENAME,
    check_ps_cmd,
    eval_ps_assign,
    eval_ps_group,
)
from sk8r.guard.commands.tokens import UNKNOWN, VARIABLE, Token, tokenize
from sk8r.guard.commands.wrappers import unwrap_command
from sk8r.guard.models import GuardDecision

_BASH_STMT_SEPS = frozenset({";", "\n", "&&", "||", "|", "|&", "&", "{", "}", "(", ")"})
_PS_STMT_SEPS = frozenset({";", "\n", "&&", "||", "|", "&", "{", "}"})
_BASH_PREFIX_KEYWORDS = frozenset({"if", "elif", "while", "until", "then", "else", "do", "done", "fi", "!", "coproc"})
_PS_PREFIX_KEYWORDS = frozenset({"else", "try", "catch", "finally"})
_PS_COND_KEYWORDS = frozenset({"if", "elseif", "while", "switch"})
_CD_COMMANDS = frozenset({"cd", "chdir", "set-location", "sl", "pushd", "push-location"})
_BASH_ASSIGN_BUILTINS = frozenset({"export", "readonly", "local", "typeset", "declare", "read", "mapfile", "readarray", "unset"})
MAX_COMMAND_CHARS = 1_000_000


def _check_subshell(name: str, args: list[str], state: CommandState, *, piped: bool, stdin_script: bool) -> GuardDecision | None:
    if state.depth >= 4:
        return unclear_decision("Nested shell command is too deep to verify.")
    inner_shell, script = extract_subshell_script(name, args)
    if script is None:
        return unclear_decision(f"Commands passed on standard input to `{name}` are not clear.") if (piped or stdin_script) else None
    if script == UNKNOWN:
        return unclear_decision(f"The command passed to `{name}` is encoded or not clear.")
    safe_script = script.replace(UNKNOWN, "$__sk8r_unknown__")
    return _eval_script(safe_script, clone_state(state, "powershell" if inner_shell == "cmd" else inner_shell), inner_shell == "cmd")


def _eval_nested(script: str, state: CommandState, *, same_shell: bool = False) -> GuardDecision | None:
    if state.depth >= 4:
        return unclear_decision("Nested shell command is too deep to verify.")
    if not same_shell:
        return _eval_script(script, clone_state(state), False)
    state.depth += 1
    try:
        return _eval_script(script, state, False)
    finally:
        state.depth -= 1


def _dispatch(
    name: str, args: list[str], sep: str, state: CommandState, piped: bool, cmd_mode: bool, stdin_script: bool
) -> GuardDecision | None:
    powershell = state.shell == "powershell"
    if name in _CD_COMMANDS:
        update_cwd(extract_cd_target(args, shell=state.shell, cmd_mode=cmd_mode), sep, state, push=name in ("pushd", "push-location"))
        return None
    if name in ("popd", "pop-location"):
        if state.dir_stack:
            prev, popped = list(state.cwds), state.dir_stack.pop()
            state.old_cwds, state.cwds = prev, merge_cwds(prev, popped, sep, max_cwds=MAX_CWDS, created_dirs=state.created_dirs)
        else:
            state.cwds = [None]
        return None
    if not powershell and name == "mkdir":
        record_created_dirs(args, state)
        return None
    if not powershell and name in _BASH_ASSIGN_BUILTINS:
        handle_bash_assign_builtin(name, args, state)
        return None
    if not powershell and name == "eval":
        joined = " ".join(args[1:] if args and args[0] == "--" else args)
        return unclear_decision("The command passed to `eval` contains an unknown value.") if UNKNOWN in joined else (_eval_nested(joined, state, same_shell=True) if joined.strip() else None)
    if powershell and name in ("iex", "invoke-expression"):
        ps_args = [a for a in args if a != "," and not a.startswith("-")]
        if not ps_args:
            return unclear_decision("The command passed to `Invoke-Expression` is not clear.") if piped else None
        joined = " ".join(ps_args)
        return unclear_decision("The command passed to `Invoke-Expression` contains an unknown value.") if UNKNOWN in joined else _eval_nested(joined, state, same_shell=True)
    if name in SHELLS:
        return _check_subshell(name, args, state, piped=piped, stdin_script=stdin_script)
    if cmd_mode:
        operands = [a for a in args if not (a.startswith("/") and "/" not in a[1:])]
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
    if name in BASH_MOVE:
        return check_bash_mv(args, state)
    return check_find(args, state, eval_script_fn=_eval_script, dispatch_fn=_dispatch) if name == "find" else None


def _eval_statement(tokens: list[Token], sep: str, state: CommandState, piped: bool, cmd_mode: bool) -> GuardDecision | None:
    powershell = state.shell == "powershell"
    for tok in tokens:
        for nested in tok.nested:
            if (issue := _eval_nested(nested, state)) is not None:
                return issue
    if not powershell and try_safe_mktemp_assign(tokens, state):
        return None
    if not powershell and tokens and not tokens[0].operator and cmd_name(tokens[0].text, powershell=False) == "eval" and is_safe_eval_nested(tokens):
        return None
    if powershell and tokens and not tokens[0].operator and tokens[0].text.startswith(VARIABLE):
        handled, issue = eval_ps_assign(tokens, sep, state, piped=piped, eval_stmt_fn=_eval_statement, eval_tokens_fn=_eval_tokens, clone_fn=clone_state)
        if handled:
            return issue
    expanded_words, exp_issue, stdin_script = expand_stmt(tokens, state, cmd_mode=cmd_mode, eval_tokens_fn=_eval_tokens)
    if exp_issue is not None or not expanded_words:
        return exp_issue
    if not powershell and len(expanded_words) == 1:
        if match := ASSIGN_RE.match(expanded_words[0]):
            state.env[match.group(1)] = (match.group(2),)
            return None
        if comp := COMPOUND_ASSIGN_RE.match(expanded_words[0]):
            state.env[comp.group(1)] = (UNKNOWN,)
            return None
    cmd_words, wrap_issue = unwrap_command(expanded_words, state, eval_script_fn=_eval_script)
    if wrap_issue is not None or not cmd_words:
        return wrap_issue
    if state.depth > 0 and UNKNOWN in cmd_words[0]:
        return unclear_decision("The nested command to execute contains an unknown value.")
    return _dispatch(cmd_name(cmd_words[0], powershell=powershell or cmd_mode), cmd_words[1:], sep, state, piped, cmd_mode, stdin_script)


def _eval_tokens(tokens: list[Token], state: CommandState, cmd_mode: bool) -> GuardDecision | None:
    powershell = state.shell == "powershell"
    seps, prefixes = (_PS_STMT_SEPS, _PS_PREFIX_KEYWORDS) if powershell else (_BASH_STMT_SEPS, _BASH_PREFIX_KEYWORDS)
    idx, piped, ps_open_block = 0, False, False
    and_entry: tuple[list[Path | None], dict[str, tuple[str, ...]]] | None = None
    block_stack: list[tuple[list[Path | None], dict[str, tuple[str, ...]]]] = []
    while idx < len(tokens):
        if tokens[idx].operator:
            op = tokens[idx].text
            if not powershell and op == "(":
                end = find_matching_paren(tokens, idx)
                if (issue := _eval_tokens(tokens[idx + 1 : end], clone_state(state), cmd_mode)) is not None:
                    return issue
                idx, piped = end + 1, False
                continue
            if powershell and op == "{" and ps_open_block:
                block_stack.append((list(state.cwds), dict(state.env)))
                ps_open_block = False
            elif powershell and op == "}" and block_stack:
                merge_uncertain(state, *block_stack.pop())
            piped, idx = op in ("|", "|&"), idx + 1
            continue
        while idx < len(tokens) and not tokens[idx].operator and (tokens[idx].text.lower() if powershell else tokens[idx].text) in prefixes:
            kw = tokens[idx].text.lower() if powershell else tokens[idx].text
            if not powershell and kw in ("if", "while", "until"):
                block_stack.append((list(state.cwds), dict(state.env)))
            elif not powershell and kw in ("fi", "done") and block_stack:
                merge_uncertain(state, *block_stack.pop())
            elif powershell and kw in ("else", "try", "catch", "finally"):
                ps_open_block = True
            idx += 1
        if idx >= len(tokens) or tokens[idx].operator:
            continue
        if not powershell and tokens[idx].text == "case":
            block_stack.append((list(state.cwds), dict(state.env)))
        elif not powershell and tokens[idx].text == "esac" and block_stack:
            merge_uncertain(state, *block_stack.pop())
            idx += 1
            continue
        if not powershell and tokens[idx].text == "for" and idx + 3 < len(tokens) and tokens[idx + 2].text == "in":
            block_stack.append((list(state.cwds), dict(state.env)))
            var_name, idx, vals = tokens[idx + 1].text, idx + 3, []
            while idx < len(tokens) and not tokens[idx].operator:
                for item in expand_vars(tokens[idx].text, state.env, state.cwds, powershell=False):
                    vals.extend(expand_braces(item) if tokens[idx].has_brace else (item,))
                idx += 1
            state.env[var_name] = tuple(vals) or (UNKNOWN,)
            continue
        if powershell and tokens[idx].text.lower() == "foreach" and idx + 1 < len(tokens) and tokens[idx + 1].text == "(":
            ps_open_block, end = True, find_matching_paren(tokens, idx + 1)
            inner = tokens[idx + 2 : end]
            var_name = inner[0].text.strip(VARIABLE).lower() if inner else ""
            in_idx = next((i for i, t in enumerate(inner) if not t.operator and t.text.lower() == "in"), -1)
            vals, issue = eval_ps_group(inner[in_idx + 1 :] if in_idx >= 0 else [], state, _eval_tokens, clone_state)
            if issue is not None:
                return issue
            if var_name:
                state.env[var_name] = tuple(vals) or (UNKNOWN,)
            idx = end + 1
            continue
        if powershell and tokens[idx].text.lower() in _PS_COND_KEYWORDS and idx + 1 < len(tokens) and tokens[idx + 1].text == "(":
            ps_open_block, end = True, find_matching_paren(tokens, idx + 1)
            if (issue := eval_ps_group(tokens[idx + 2 : end], state, _eval_tokens, clone_state)[1]) is not None:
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
        if stmt:
            if sep == "&&" and and_entry is None:
                and_entry = (list(state.cwds), dict(state.env))
            sub_target = clone_state(state) if sep in ("|", "|&", "&") else state
            pending_or: list[Path | None] | None = None
            if sep == "||" and not stmt[0].operator and cmd_name(stmt[0].text, powershell=powershell) in _CD_COMMANDS:
                preview, _, _ = expand_stmt(stmt, state, cmd_mode=cmd_mode, eval_tokens_fn=_eval_tokens)
                target = extract_cd_target(preview[1:], shell=state.shell, cmd_mode=cmd_mode)
                pending_or = compute_next_cwds(target, shell=state.shell, cwds=state.cwds, old_cwds=state.old_cwds, push=cmd_name(stmt[0].text, powershell=powershell) in ("pushd", "push-location"))
            if (issue := _eval_statement(stmt, sep, sub_target, piped, cmd_mode)) is not None:
                return issue
            if pending_or is not None and or_branch_exits(tokens, idx + 1, powershell=powershell):
                state.old_cwds, state.cwds = list(state.cwds), (pending_or if len(pending_or) <= MAX_CWDS else [None])
            if sep != "&&" and and_entry is not None:
                merge_uncertain(state, *and_entry)
                and_entry = None
        if powershell and sep == "}" and block_stack:
            merge_uncertain(state, *block_stack.pop())
        piped, idx = sep in ("|", "|&"), idx + (1 if idx < len(tokens) else 0)
    if and_entry is not None:
        merge_uncertain(state, *and_entry)
    while block_stack:
        merge_uncertain(state, *block_stack.pop())
    return None


def _eval_script(script: str, state: CommandState, cmd_mode: bool) -> GuardDecision | None:
    return _eval_tokens(tokenize(script, powershell=state.shell == "powershell"), state, cmd_mode)


def check_command(
    command: str, *, shell: str, cwd: Path, project_root: Path | None = None, protected_files: Iterable[str] = ()
) -> GuardDecision:
    if not isinstance(command, str) or not command.strip():
        return GuardDecision(allowed=True, code="ok", reason="No command to check.")
    if len(command) > MAX_COMMAND_CHARS:
        return unclear_decision("The command is too long to check safely.")
    if not isinstance(shell, str) or not isinstance(cwd, (Path, str)) or (project_root is not None and not isinstance(project_root, (Path, str))):
        return unclear_decision("Could not safely read this command.")
    norm_shell = "powershell" if shell.lower() in ("powershell", "pwsh") else "bash"
    try:
        cwd_path = Path(cwd)
        ctx = build_protected_context(cwd_path, project_root=Path(project_root) if project_root is not None else None, protected_files=protected_files)
        resolved = cwd_path.resolve(strict=False)
        state = CommandState(norm_shell, ctx, [resolved], initial_env(resolved, ctx.project_root, powershell=norm_shell == "powershell"))
        issue = _eval_script(command, state, False)
    except (OSError, ValueError, TypeError, RuntimeError, RecursionError):
        return unclear_decision("Could not safely read this command.")
    return issue if issue is not None else GuardDecision(allowed=True, code="ok", reason="Command check passed.")
