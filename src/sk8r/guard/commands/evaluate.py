"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from sk8r.guard.commands.collect import (
    BASH_ASSIGN_BUILTINS,
    BASH_PREFIX_KEYWORDS,
    BASH_STMT_SEPS,
    CD_COMMANDS,
    POPD_COMMANDS,
    PS_COND_KEYWORDS,
    PS_PREFIX_KEYWORDS,
    PS_STMT_SEPS,
    collect_env_and_cwds,
    is_safe_eval_nested,
    is_safe_mktemp,
)
from sk8r.guard.commands.context import build_protected_context
from sk8r.guard.commands.expand import (
    expand_stmt_tokens,
    find_matching_paren,
    initial_env,
    is_ps_literal_list,
)
from sk8r.guard.commands.find_handler import check_find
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
    apply_cd_target,
    check_bash_mv,
    check_move,
    check_targets,
    clone_state,
    cmd_name,
    extract_cd_target,
    unclear_decision,
)
from sk8r.guard.commands.ps_handlers import (
    PS_DELETE,
    PS_MOVE,
    PS_RENAME,
    check_ps_cmd,
    eval_join_path,
    eval_ps_group,
    split_ps_assign,
)
from sk8r.guard.commands.tokens import UNKNOWN, Token, tokenize
from sk8r.guard.commands.wrappers import (
    check_unknown_command,
    extract_subshell_script,
    unwrap_command,
)
from sk8r.guard.models import GuardDecision

MAX_COMMAND_CHARS = 1_000_000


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


def _dispatch(name: str, args: list[str], state: CommandState, piped: bool, cmd_mode: bool, stdin_script: bool) -> GuardDecision | None:
    powershell = state.shell == "powershell"
    if name in CD_COMMANDS or name in POPD_COMMANDS or (not powershell and name in BASH_ASSIGN_BUILTINS):
        return None
    if not powershell and name == "eval":
        joined = " ".join(args[1:] if args and args[0] == "--" else args)
        return unclear_decision("The command passed to `eval` contains an unknown value.") if UNKNOWN in joined else (_eval_nested(joined, state, same_shell=True) if joined.strip() else None)
    if not powershell and name == "trap":
        pos = [] if any(a in ("-p", "-l") for a in args) else [a for a in args if not a.startswith("-")]
        if not pos or pos[0] in ("", "-"):
            return None
        return unclear_decision("The command passed to `trap` contains an unknown value.") if UNKNOWN in pos[0] else _eval_nested(pos[0], state, same_shell=True)
    if powershell and name in ("iex", "invoke-expression"):
        ps_args = [a for a in args if a != "," and not a.startswith("-")]
        if not ps_args:
            return unclear_decision("The command passed to `Invoke-Expression` is not clear.") if piped else None
        joined = " ".join(ps_args)
        return unclear_decision("The command passed to `Invoke-Expression` contains an unknown value.") if UNKNOWN in joined else _eval_nested(joined, state, same_shell=True)
    if name in SHELLS:
        if state.depth >= 4:
            return unclear_decision("Nested shell command is too deep to verify.")
        inner_shell, script, chdir_seen = extract_subshell_script(name, args)
        if script is None:
            return unclear_decision(f"Commands passed on standard input to `{name}` are not clear.") if (piped or stdin_script) else None
        if script == UNKNOWN:
            return unclear_decision(f"The command passed to `{name}` is encoded or not clear.")
        sub_state = clone_state(state, "powershell" if inner_shell == "cmd" else inner_shell, cwds=[None] if chdir_seen else state.cwds)
        return _eval_script(script.replace(UNKNOWN, "$__sk8r_unknown__"), sub_state, inner_shell == "cmd")
    if cmd_mode:
        operands = [a for a in args if not (a.startswith("/") and "/" not in a[1:])]
        return check_targets(operands, state) if name in CMD_DELETE else (check_move(operands[:-1], operands[-1] if len(operands) >= 2 else None, state) if name in CMD_MOVE else None)
    if powershell:
        return check_ps_cmd(name, args, state, piped=piped) if name in (PS_DELETE | PS_MOVE | PS_RENAME) else check_unknown_command(name, args, powershell=True)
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
    if name == "find":
        return check_find(args, state, eval_script_fn=_eval_script, dispatch_fn=lambda n, a, _s, st, p, cm, ss: _dispatch(n, a, st, p, cm, ss))
    return check_unknown_command(name, args, powershell=False)


def _eval_statement(tokens: list[Token], state: CommandState, piped: bool, cmd_mode: bool) -> tuple[GuardDecision | None, list[str]]:
    powershell = state.shell == "powershell"
    for tok in tokens:
        for nested in tok.nested:
            if (issue := _eval_nested(nested, state)) is not None:
                return issue, []
    if (
        not powershell
        and len(tokens) == 1
        and not tokens[0].operator
        and (m := ASSIGN_RE.match(tokens[0].text))
        and is_safe_mktemp([Token(m.group(2), nested=tokens[0].nested)])
    ):
        return None, []
    if not powershell and tokens and not tokens[0].operator and cmd_name(tokens[0].text, powershell=False) == "eval" and is_safe_eval_nested(tokens):
        return None, []
    if powershell and (parsed := split_ps_assign(tokens)) is not None:
        _, op, rhs = parsed
        if not rhs or is_ps_literal_list(rhs) or eval_join_path(rhs, state.env, state.cwds) is not None:
            return None, []
        if op == "=" and len(rhs) >= 2 and rhs[0].operator and rhs[0].text in ("(", "@(") and rhs[-1].operator and rhs[-1].text == ")":
            return eval_ps_group(rhs[1:-1], state, _eval_tokens)[1], []
        return _eval_statement(rhs, state, piped, False)
    expanded_words, exp_issue, stdin_script = expand_stmt_tokens(
        tokens, state.env, state.cwds, powershell=powershell, cmd_mode=cmd_mode,
        eval_group_fn=lambda inner: eval_ps_group(inner, state, _eval_tokens),
    )
    if exp_issue is not None or not expanded_words:
        return (exp_issue if isinstance(exp_issue, GuardDecision) else None), []
    if not powershell and len(expanded_words) == 1 and (ASSIGN_RE.match(expanded_words[0]) or COMPOUND_ASSIGN_RE.match(expanded_words[0])):
        return None, []
    cmd_words, wrap_issue, chdir_seen = unwrap_command(expanded_words, state, eval_script_fn=_eval_script)
    if wrap_issue is not None or not cmd_words:
        return wrap_issue, []
    if state.depth > 0 and UNKNOWN in cmd_words[0]:
        return unclear_decision("The nested command to execute contains an unknown value."), []
    run_state = CommandState(state.shell, state.ctx, [None], state.env, state.depth, state.budget) if chdir_seen else state
    return _dispatch(cmd_name(cmd_words[0], powershell=powershell or cmd_mode), cmd_words[1:], run_state, piped, cmd_mode, stdin_script), cmd_words


def _step_and_chain(
    cmd_words: list[str], base_cwds: list[Path | None], chain_cwds: list[Path | None] | None,
    chain_old: list[Path | None], chain_stack: list[list[Path | None]], *, shell: str, cmd_mode: bool,
) -> tuple[list[Path | None] | None, list[Path | None]]:
    if not cmd_words:
        return chain_cwds, chain_old
    name = cmd_name(cmd_words[0], powershell=(shell == "powershell") or cmd_mode)
    cur = base_cwds if chain_cwds is None else chain_cwds
    if name in POPD_COMMANDS:
        return (chain_stack.pop() if chain_stack else [None]), cur
    if name not in CD_COMMANDS:
        return chain_cwds, chain_old
    push = name in ("pushd", "push-location")
    target = extract_cd_target(cmd_words[1:], shell=shell, cmd_mode=cmd_mode)
    if target == "-":
        return list(chain_old), cur
    nxt = apply_cd_target(target, cur, shell=shell, push=push)
    if nxt is None:
        return chain_cwds, chain_old
    if push:
        chain_stack.append(list(cur))
    return (nxt if len(nxt) <= MAX_CWDS else [None]), cur


def _eval_tokens(tokens: list[Token], state: CommandState, cmd_mode: bool) -> GuardDecision | None:
    powershell = state.shell == "powershell"
    seps, prefixes = (PS_STMT_SEPS, PS_PREFIX_KEYWORDS) if powershell else (BASH_STMT_SEPS, BASH_PREFIX_KEYWORDS)
    state.env, all_cwds = collect_env_and_cwds(tokens, state, cmd_mode=cmd_mode)
    state.cwds = all_cwds
    idx, piped = 0, False
    chain_cwds: list[Path | None] | None = None
    chain_old: list[Path | None] = [None]
    chain_stack: list[list[Path | None]] = []
    while idx < len(tokens):
        if tokens[idx].operator:
            op, chain_cwds, chain_old, chain_stack = tokens[idx].text, None, list[Path | None]([None]), []
            if not powershell and op == "(":
                end = find_matching_paren(tokens, idx)
                if end > idx + 1 and (issue := _eval_tokens(tokens[idx + 1 : end], clone_state(state), cmd_mode)) is not None:
                    return issue
                idx, piped = end + 1, False
                continue
            piped, idx = op in ("|", "|&"), idx + 1
            continue
        while idx < len(tokens) and not tokens[idx].operator and (tokens[idx].text.lower() if powershell else tokens[idx].text) in prefixes:
            kw, chain_cwds, chain_old, chain_stack = (tokens[idx].text.lower() if powershell else tokens[idx].text), None, list[Path | None]([None]), []
            idx += 2 if kw in ("function", "filter") else 1
        if idx >= len(tokens) or tokens[idx].operator:
            continue
        head = tokens[idx].text.lower() if powershell else tokens[idx].text
        if not powershell and head in ("for", "case"):
            chain_cwds, chain_old, chain_stack = None, [None], []
            while idx < len(tokens) and not (tokens[idx].operator and tokens[idx].text in seps):
                for nested in tokens[idx].nested:
                    if (issue := _eval_nested(nested, state)) is not None:
                        return issue
                idx += 1
            idx += 1
            continue
        if powershell and head in (PS_COND_KEYWORDS | {"foreach"}) and idx + 1 < len(tokens) and tokens[idx + 1].text == "(":
            chain_cwds, chain_old, chain_stack = None, [None], []
            end = find_matching_paren(tokens, idx + 1)
            inner = tokens[idx + 2 : end]
            if head == "foreach":
                in_idx = next((i for i, t in enumerate(inner) if not t.operator and t.text.lower() == "in"), -1)
                inner = inner[in_idx + 1 :] if in_idx >= 0 else []
            if (issue := eval_ps_group(inner, state, _eval_tokens)[1]) is not None:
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
            stmt_state = CommandState(state.shell, state.ctx, all_cwds if chain_cwds is None else chain_cwds, state.env, state.depth, state.budget)
            issue, cmd_words = _eval_statement(stmt, stmt_state, piped, cmd_mode)
            if issue is not None:
                return issue
            if sep == "&&":
                chain_cwds, chain_old = _step_and_chain(cmd_words, all_cwds, chain_cwds, chain_old, chain_stack, shell=state.shell, cmd_mode=cmd_mode)
            else:
                chain_cwds, chain_old, chain_stack = None, [None], []
        piped, idx = sep in ("|", "|&"), idx + (1 if idx < len(tokens) else 0)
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
