"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6, GPT-6.3 Astra, GPT-6.2 Sol, DeepSeek V4.1 Flash
Date: 2026-12-31
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from pathlib import Path

from sk8r.guard.commands import (
    blocks,
    child_env,
    cmd_parse,
    collect,
    context,
    empty_values,
    expand,
    find_handler,
    git_handler,
    handlers,
    ps_handlers,
    sk8r_text,
    statements,
    wrappers,
)
from sk8r.guard.commands.script_values import split_script_values
from sk8r.guard.commands.targets import unclear_decision
from sk8r.guard.commands.token_helpers import norm_ps_dash
from sk8r.guard.commands.tokens import UNKNOWN, VARIABLE, Token, tokenize
from sk8r.guard.models import GuardDecision

MAX_COMMAND_CHARS = 1_000_000
_UNKNOWN_NAME = "__sk8r_unknown__"
_MAYBE_SEPS = frozenset({"||", "|", "|&"})
_JOINING_SEPS = _MAYBE_SEPS | {"&&"}
_PS_VALUE_STARTS = "0123456789$([@{-+!," + VARIABLE + UNKNOWN
_SAFE_EVAL_CMDS = frozenset({
    "ssh-agent", "direnv", "brew", "pyenv", "rbenv", "nodenv", "starship", "zoxide", "fnm", "mise",
})


def _eval_nested(script: str, state: handlers.CommandState) -> GuardDecision | None:
    if state.depth >= 4:
        return unclear_decision("Nested shell command is too deep to verify.")
    return _eval_script(script, handlers.clone_state(state), False)


def _dispatch(
    name: str, args: list[str], state: handlers.CommandState,
    piped: bool, cmd_mode: bool, stdin_script: bool,
) -> GuardDecision | None:
    powershell = state.shell == "powershell"
    if name in collect.CD_COMMANDS or name in collect.POPD_COMMANDS or (
        not powershell and name in collect.BASH_ASSIGN_BUILTINS
    ):
        return None
    if name in (("iex", "invoke-expression") if powershell else ("eval", "trap")):
        script = wrappers.extract_inline_script(name, args, powershell=powershell)
        if script is None:
            if powershell and piped:
                return unclear_decision("The command passed to `Invoke-Expression` is not clear.")
            return None
        if UNKNOWN in script:
            label = "Invoke-Expression" if powershell else name
            return unclear_decision(f"The command passed to `{label}` contains an unknown value.")
        return _eval_nested(script, state)
    if name in handlers.SHELLS:
        if state.depth >= 4:
            return unclear_decision("Nested shell command is too deep to verify.")
        inner_shell, script, chdir_seen = wrappers.extract_subshell_script(name, args)
        if script is None:
            if piped or stdin_script or wrappers.STDIN_FILES & set(args):
                return unclear_decision(f"Commands passed on standard input to `{name}` are not clear.")
            return None
        if script == UNKNOWN:
            return unclear_decision(f"The command passed to `{name}` is encoded or not clear.")
        is_cmd = inner_shell == "cmd"
        sub = handlers.clone_state(
            state, "powershell" if is_cmd else inner_shell, cwds=[None] if chdir_seen else state.cwds
        )
        sub.env = child_env.child_env(state, inner_shell)
        sub.exported = dict.fromkeys(sub.env, True)
        ref = f"%{_UNKNOWN_NAME}%" if is_cmd else f"${_UNKNOWN_NAME}"
        return _eval_script(script.replace(UNKNOWN, ref), sub, is_cmd)
    if name in ("source", ".") and not powershell and wrappers.STDIN_FILES & set(args[:1]):
        return unclear_decision(f"Commands passed on standard input to `{name}` are not clear.")
    if name.lower() in git_handler.GIT_COMMANDS:
        return git_handler.check_git(args, state, eval_script_fn=_eval_script)
    if cmd_mode:
        if name in handlers.BASH_DELETE - handlers.CMD_DELETE:
            return handlers.check_targets([a for a in args if not a.startswith("-")], state)
        operands = [a for a in args if not cmd_parse.is_cmd_switch(a)]
        if name in handlers.CMD_DELETE:
            return handlers.check_targets([a for a in operands if not a.startswith("-")], state)
        if name in handlers.BASH_MOVE:
            return handlers.check_bash_mv(args, state)
        if name in handlers.CMD_MOVE:
            return handlers.check_move(operands[:-1], operands[-1] if len(operands) >= 2 else None, state)
        return wrappers.check_unknown_command(name, args, powershell=True)
    if powershell:
        if name in (ps_handlers.PS_DELETE | ps_handlers.PS_MOVE | ps_handlers.PS_RENAME):
            return ps_handlers.check_ps_cmd(name, args, state, piped=piped)
        return wrappers.check_unknown_command(name, args, powershell=True)
    if name in handlers.BASH_DELETE:
        operands, stop = [], False
        for arg in args:
            if not stop and arg == "--":
                stop = True
            elif stop or not (arg.startswith("-") and len(arg) > 1):
                operands.append(arg)
        return handlers.check_targets(operands, state)
    if name in handlers.BASH_MOVE:
        return handlers.check_bash_mv(args, state)
    if name == "find":
        return find_handler.check_find(args, state, eval_script_fn=_eval_script, dispatch_fn=_dispatch)
    return wrappers.check_unknown_command(name, args, powershell=False)


def _eval_statement(
    tokens: list[Token], state: handlers.CommandState, piped: bool, cmd_mode: bool
) -> tuple[GuardDecision | None, list[str]]:
    powershell = state.shell == "powershell"
    for tok in tokens:
        for nested in tok.nested:
            if (issue := _eval_nested(nested, state)) is not None:
                return issue, []
    if (
        not powershell and len(tokens) == 2 and not tokens[0].operator
        and handlers.cmd_name(tokens[0].text, powershell=False) == "eval"
    ):
        parts = statements.single_nested_parts(tokens[1].text, tokens[1].nested)
        if parts and handlers.cmd_name(parts[0], powershell=False) in _SAFE_EVAL_CMDS:
            return None, []
    if cmd_mode:
        tokens = cmd_parse.strip_cmd_control(tokens)
        if not tokens:
            return None, []
    if powershell and not cmd_mode and (parsed := ps_handlers.split_ps_assign(tokens)) is not None:
        _, op, rhs = parsed
        if not rhs or expand.is_ps_literal_list(rhs):
            return None, []
        if op == "=" and (grouped := statements.unwrap_ps_group(rhs)) is not None:
            return ps_handlers.eval_ps_group(grouped, state, _eval_tokens)[1], []
        return _eval_statement(rhs, state, piped, False)
    if (variants := split_script_values(tokens, state, cmd_mode=cmd_mode)) is not None:
        if not variants:
            return unclear_decision("The command has too many possible values to check."), []
        words: list[str] = []
        for env, folders in variants:
            issue, words = _eval_statement(tokens, replace(state, env=env, cwds=folders), piped, cmd_mode)
            if issue is not None:
                return issue, []
        return None, words
    expanded, exp_issue, stdin_script = expand.expand_stmt_tokens(
        tokens, state.env, state.cwds, powershell=powershell, cmd_mode=cmd_mode,
        eval_group_fn=lambda inner: ps_handlers.eval_ps_group(inner, state, _eval_tokens),
    )
    if exp_issue is not None or not expanded:
        return (exp_issue if isinstance(exp_issue, GuardDecision) else None), []
    state = replace(state, prefix=())
    cmd_words, wrap_issue, chdir_seen = wrappers.unwrap_command(expanded, state, eval_script_fn=_eval_script)
    if wrap_issue is not None or not cmd_words:
        return wrap_issue, []
    if UNKNOWN in cmd_words[0] and (
        issue := wrappers.check_unknown_command("$(...)", [n for t in tokens for n in t.nested], powershell=powershell)
    ):
        return issue, []
    is_command = cmd_mode or state.called or not (tokens[0].quoted or tokens[0].text[:1] in _PS_VALUE_STARTS)
    compares = len(cmd_words) > 1 and norm_ps_dash(cmd_words[1]).lower() in ps_handlers.PS_COMPARISONS
    if powershell and compares and not is_command:
        return None, []
    is_value = powershell and not (cmd_mode or state.called) and tokens[0].text.startswith(VARIABLE)
    if (state.depth > 0 or cmd_mode) and UNKNOWN in cmd_words[0] and (not is_value or _UNKNOWN_NAME in tokens[0].text):
        return unclear_decision("The nested command to execute contains an unknown value."), []
    run_state = replace(state, cwds=[None]) if chdir_seen else state
    name = handlers.cmd_name(cmd_words[0], powershell=powershell or cmd_mode)
    return _dispatch(name, cmd_words[1:], run_state, piped, cmd_mode, stdin_script), cmd_words


def _step_and_chain(
    cmd_words: list[str], base_cwds: list[Path | None], chain_cwds: list[Path | None] | None,
    *, shell: str, cmd_mode: bool, certain: bool,
) -> list[Path | None] | None:
    if not cmd_words:
        return chain_cwds
    name = handlers.cmd_name(cmd_words[0], powershell=(shell == "powershell") or cmd_mode)
    if name in collect.POPD_COMMANDS:
        return None
    if name not in collect.CD_COMMANDS:
        return chain_cwds
    target = handlers.extract_cd_target(cmd_words[1:], shell=shell, cmd_mode=cmd_mode)
    push = name in ("pushd", "push-location")
    if not certain or target == "-" or (push and target is None):
        return None
    cur = base_cwds if chain_cwds is None else chain_cwds
    nxt = handlers.apply_cd_target(target, cur, shell=shell, push=push)
    return chain_cwds if nxt is None else (nxt if len(nxt) <= handlers.MAX_CWDS else [None])


def _eval_tokens(tokens: list[Token], state: handlers.CommandState, cmd_mode: bool) -> GuardDecision | None:
    powershell = state.shell == "powershell"
    state.env, all_cwds, loop_values = collect.collect_env_and_cwds(tokens, state, cmd_mode=cmd_mode)
    state.cwds = all_cwds
    state.chain_is_certain &= not blocks.has_indirect_calls(tokens, powershell=powershell)
    piped, chain_cwds, prev_sep = False, None, ""
    reader: list[Token] = []
    for item in statements.iter_statements(tokens, powershell=powershell, cmd_mode=cmd_mode):
        before, prev_sep = prev_sep, item.sep
        env = loop_values.env_for(item.tokens, state.env)
        exported = loop_values.exported_for(item.tokens, state.exported)
        here = replace(state, env=env, exported=exported, called=before == "&")
        reads_from, reader = reader, item.tokens if item.kind == "cmd" else []
        if item.kind == "subshell":
            chain_cwds, piped = None, False
            if (issue := wrappers.check_process_input(reads_from, item.tokens)) is not None:
                return issue
            if item.tokens and (issue := _eval_tokens(item.tokens, handlers.clone_state(here), cmd_mode)):
                return issue
            continue
        if item.kind == "op" and item.sep == "\n" and before in _JOINING_SEPS:
            prev_sep = before
            continue
        if item.kind == "op":
            chain_cwds, piped = None, item.sep in ("|", "|&")
            continue
        if item.kind == "bash_header":
            chain_cwds, piped = None, item.sep in ("|", "|&")
            for tok in item.tokens:
                for nested in tok.nested:
                    if (issue := _eval_nested(nested, here)) is not None:
                        return issue
            continue
        if item.kind in ("ps_cond", "ps_foreach"):
            chain_cwds = None
            inner = item.tokens[1:] if item.kind == "ps_foreach" else item.tokens
            if (issue := ps_handlers.eval_ps_group(inner, here, _eval_tokens)[1]) is not None:
                return issue
            continue
        if item.had_prefix:
            chain_cwds = None
        if item.tokens:
            stmt_state = replace(here, cwds=all_cwds if chain_cwds is None else chain_cwds)
            issue, cmd_words = _eval_statement(item.tokens, stmt_state, piped, cmd_mode)
            if issue is not None:
                empty = empty_values.names_that_may_be_empty(item.tokens, env, powershell=powershell)
                known = replace(stmt_state, env=empty_values.without_empty(env, empty))
                if empty and _eval_statement(item.tokens, known, piped, cmd_mode)[0] is None:
                    return empty_values.empty_value_decision(issue, empty[0], powershell=powershell)
                return issue
            certain = before not in _MAYBE_SEPS and not item.negated and not any(
                VARIABLE in t.text
                and len(expand.expand_vars(t.text, env, stmt_state.cwds, powershell=powershell)) > 1
                for t in item.tokens
            )
            chain_cwds = (
                _step_and_chain(cmd_words, all_cwds, chain_cwds, shell=state.shell, cmd_mode=cmd_mode, certain=certain)
                if item.sep == "&&" and state.chain_is_certain else None
            )
        piped = item.sep in ("|", "|&")
    return None


def _eval_script(script: str, state: handlers.CommandState, cmd_mode: bool) -> GuardDecision | None:
    toks = cmd_parse.tokenize_cmd(script) if cmd_mode else tokenize(script, powershell=state.shell == "powershell")
    return _eval_tokens(toks, state, cmd_mode)


def check_command(
    command: str, *, shell: str, cwd: Path,
    project_root: Path | None = None, protected_files: Iterable[str] = (),
    is_guard_path: Callable[[str], bool] | None = None, cwd_known: bool = True,
) -> GuardDecision:
    if not isinstance(command, str) or not command.strip():
        return GuardDecision(allowed=True, code="ok", reason="No command to check.")
    if len(command) > MAX_COMMAND_CHARS:
        return unclear_decision("The command is too long to check safely.")
    if not isinstance(shell, str) or not isinstance(cwd, (Path, str)) or (project_root is not None and not isinstance(project_root, (Path, str))):
        return unclear_decision("Could not safely read this command.")
    low_shell = shell.lower()
    cmd_mode = low_shell in ("cmd", "cmd.exe")
    norm_shell = "powershell" if low_shell in ("powershell", "pwsh") or cmd_mode else "bash"
    try:
        cwd_path = Path(cwd)
        ctx = context.build_protected_context(
            cwd_path, project_root=Path(project_root) if project_root is not None else None,
            protected_files=protected_files, is_guard_path=is_guard_path,
        )
        resolved = cwd_path.resolve(strict=False) if cwd_known else None
        env = expand.initial_env(resolved, ctx.project_root, powershell=norm_shell == "powershell")
        state = handlers.CommandState(norm_shell, ctx, [resolved], env, exported=dict.fromkeys(env, True))
        command = sk8r_text.mask_literal_text(command, resolved, ctx.project_root)
        issue = _eval_script(command, state, cmd_mode)
    except (OSError, ValueError, TypeError, RuntimeError, RecursionError):
        return unclear_decision("Could not safely read this command.")
    return issue if issue is not None else GuardDecision(allowed=True, code="ok", reason="Command check passed.")
