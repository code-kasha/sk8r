"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from sk8r.guard.commands.expand import (
    MAX_EXPANSIONS,
    expand_braces,
    expand_vars,
    find_matching_paren,
    is_ps_literal_list,
)
from sk8r.guard.commands.handlers import (
    ASSIGN_RE,
    COMPOUND_ASSIGN_RE,
    MAX_CWDS,
    CommandState,
    apply_cd_target,
    cmd_name,
    extract_cd_target,
)
from sk8r.guard.commands.ps_handlers import eval_join_path, split_ps_assign
from sk8r.guard.commands.tokens import DEFAULT_SEP, UNKNOWN, VARIABLE, Token, tokenize

BASH_STMT_SEPS = frozenset({";", "\n", "&&", "||", "|", "|&", "&", "{", "}", "(", ")", ";;", ";&", ";;&"})
PS_STMT_SEPS = frozenset({";", "\n", "&&", "||", "|", "&", "{", "}"})
BASH_PREFIX_KEYWORDS = frozenset({"if", "elif", "while", "until", "then", "else", "do", "done", "fi", "!", "coproc", "esac", "function"})
PS_PREFIX_KEYWORDS = frozenset({"else", "try", "catch", "finally", "function", "filter"})
PS_COND_KEYWORDS = frozenset({"if", "elseif", "while", "switch"})
CD_COMMANDS = frozenset({"cd", "chdir", "set-location", "sl", "pushd", "push-location"})
POPD_COMMANDS = frozenset({"popd", "pop-location"})
BASH_ASSIGN_BUILTINS = frozenset({"export", "readonly", "local", "typeset", "declare", "read", "mapfile", "readarray", "unset", "getopts"})
_PS_VAR_BUILTINS = frozenset({"set-variable", "sv", "set", "new-variable", "nv", "clear-variable", "clv", "remove-variable", "rv"})
_STACK_ROTATE_RE = re.compile(r"^[+-]\d+$")
_BRACE_TAINT_RE = re.compile(rf"{VARIABLE}([A-Za-z_]\w*){DEFAULT_SEP}{UNKNOWN}{VARIABLE}")
_SAFE_EVAL_CMDS = frozenset({"ssh-agent", "direnv", "brew", "pyenv", "rbenv", "nodenv", "starship", "zoxide", "fnm", "mise"})
_BASH_REPEAT_KEYWORDS = frozenset({"for", "while", "until", "function", "trap"})
_PS_REPEAT_KEYWORDS = frozenset({"for", "foreach", "foreach-object", "%", "while", "do", "function", "filter", "trap"})


def _is_safe_nested_cmd(tokens: list[Token], pos: int, allowed: frozenset[str], *, no_tmpdir: bool = False) -> bool:
    if len(tokens) != pos + 1 or tokens[pos].text != UNKNOWN or len(tokens[pos].nested) != 1:
        return False
    parts = [t.text for t in tokenize(tokens[pos].nested[0], powershell=False) if not t.operator]
    if not parts or cmd_name(parts[0], powershell=False) not in allowed:
        return False
    return not (no_tmpdir and any(p == "-p" or p.startswith("--tmpdir") for p in parts[1:]))


def is_safe_mktemp(tokens: list[Token]) -> bool:
    return _is_safe_nested_cmd(tokens, 0, frozenset({"mktemp"}), no_tmpdir=True)


def is_safe_eval_nested(tokens: list[Token]) -> bool:
    return _is_safe_nested_cmd(tokens, 1, _SAFE_EVAL_CMDS)


def _iter_stmts(tokens: list[Token], *, powershell: bool) -> list[list[Token]]:
    seps, stmts, idx = (PS_STMT_SEPS if powershell else BASH_STMT_SEPS), [], 0
    while idx < len(tokens):
        if tokens[idx].operator:
            idx = (find_matching_paren(tokens, idx) + 1) if (not powershell and tokens[idx].text == "(") else (idx + 1)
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
        if stmt:
            stmts.append(stmt)
        idx += 1
    return stmts


def _add_val(collected: dict[str, list[str]], tainted: set[str], name: str, val: str) -> None:
    (tainted.add(name) if UNKNOWN in val else collected.setdefault(name, []).append(val))


def _collect_bash_builtin(name: str, args: list[str], collected: dict[str, list[str]], tainted: set[str]) -> None:
    if name in ("read", "mapfile", "readarray", "unset"):
        tainted.update(a for a in args if not a.startswith("-") and a.isidentifier())
    elif name == "getopts":
        pos = [a for a in args if not a.startswith("-")]
        if len(pos) >= 2 and pos[1].isidentifier():
            tainted.add(pos[1])
    elif name == "printf":
        for i, a in enumerate(args):
            if a == "-v" and i + 1 < len(args) and args[i + 1].isidentifier():
                tainted.add(args[i + 1])
            elif a.startswith("-v") and len(a) > 2 and a[2:].isidentifier():
                tainted.add(a[2:])
    else:
        tricky = any(a.startswith("-") and a not in ("--", "-x", "-g") for a in args)
        for a in args:
            if a.startswith("-"):
                continue
            if not tricky and (m := ASSIGN_RE.match(a)):
                _add_val(collected, tainted, m.group(1), m.group(2))
            elif cm := COMPOUND_ASSIGN_RE.match(a):
                tainted.add(cm.group(1))
            elif tricky and a.isidentifier():
                tainted.add(a)


def _nested_script(name: str, stmt: list[Token], *, powershell: bool) -> str | None:
    if not powershell and name == "eval" and not is_safe_eval_nested(stmt):
        return " ".join(t.text for t in stmt[1:] if not t.operator and t.text != "--")
    if not powershell and name == "trap":
        args = [t.text for t in stmt[1:] if not t.operator]
        pos = [] if any(a in ("-p", "-l") for a in args) else [a for a in args if not a.startswith("-")]
        return pos[0] if (pos and pos[0] not in ("", "-")) else None
    if powershell and name in ("iex", "invoke-expression"):
        return " ".join(t.text for t in stmt[1:] if not t.operator and t.text != "," and not t.text.startswith("-"))
    return None


def _collect_ps_vals(var_name: str, rhs: list[Token], collected: dict[str, list[str]], tainted: set[str], *, allow_join: bool = False) -> None:
    if not var_name:
        return
    if not rhs:
        tainted.add(var_name)
    elif is_ps_literal_list(rhs):
        for tok in rhs:
            if not tok.operator:
                _add_val(collected, tainted, var_name, tok.text)
    elif allow_join and (joined := eval_join_path(rhs, {}, [None])) is not None:
        for val in joined:
            _add_val(collected, tainted, var_name, val)
    else:
        tainted.add(var_name)


def _collect_from_tokens(
    tokens: list[Token], *, powershell: bool, collected: dict[str, list[str]], tainted: set[str], cd_stmts: list[tuple[str, list[Token]]], depth: int
) -> bool:
    if depth >= 4:
        return True
    kws = _PS_REPEAT_KEYWORDS if powershell else _BASH_REPEAT_KEYWORDS
    repeatable = any(
        ((t.text.lower() if powershell else t.text) in kws if not t.operator else (powershell and t.text in ("{", "&")) or (not powershell and t.text == "(" and i + 1 < len(tokens) and tokens[i + 1].operator and tokens[i + 1].text == ")"))
        for i, t in enumerate(tokens)
    )
    for tok in tokens:
        if not tok.operator and DEFAULT_SEP in tok.text:
            tainted.update(m.group(1) for m in _BRACE_TAINT_RE.finditer(tok.text))
    prefixes = PS_PREFIX_KEYWORDS if powershell else BASH_PREFIX_KEYWORDS
    for raw_stmt in _iter_stmts(tokens, powershell=powershell):
        idx = 0
        while idx < len(raw_stmt) and not raw_stmt[idx].operator and (raw_stmt[idx].text.lower() if powershell else raw_stmt[idx].text) in prefixes:
            idx += 2 if (raw_stmt[idx].text.lower() if powershell else raw_stmt[idx].text) in ("function", "filter") else 1
        stmt = raw_stmt[idx:]
        if not stmt or stmt[0].operator:
            continue
        head = stmt[0].text.lower() if powershell else stmt[0].text
        if not powershell and head == "for" and len(stmt) >= 2 and not stmt[1].operator:
            if len(stmt) >= 3 and not stmt[2].operator and stmt[2].text == "in":
                for tok in stmt[3:]:
                    if not tok.operator:
                        for item in (expand_braces(tok.text) if tok.has_brace else (tok.text,)):
                            _add_val(collected, tainted, stmt[1].text, item)
            else:
                tainted.add(stmt[1].text)
            continue
        if powershell and head == "foreach" and len(stmt) >= 2 and stmt[1].operator and stmt[1].text == "(":
            inner = stmt[2 : find_matching_paren(stmt, 1)]
            in_idx = next((i for i, t in enumerate(inner) if not t.operator and t.text.lower() == "in"), -1)
            _collect_ps_vals(inner[0].text.strip(VARIABLE).lower() if inner else "", inner[in_idx + 1 :] if in_idx >= 0 else [], collected, tainted)
            continue
        if powershell and (parsed := split_ps_assign(stmt)) is not None:
            var_name, op, rhs = parsed
            inner = rhs[1:-1] if (len(rhs) >= 2 and rhs[0].operator and rhs[0].text in ("(", "@(") and rhs[-1].operator and rhs[-1].text == ")") else rhs
            _collect_ps_vals(var_name, inner if op == "=" else [], collected, tainted, allow_join=True)
            continue
        if not powershell:
            pos = 0
            while pos < len(stmt) and not stmt[pos].operator:
                if m := ASSIGN_RE.match(stmt[pos].text):
                    val = str(Path(tempfile.gettempdir()) / "__sk8r_mktemp__") if is_safe_mktemp([Token(m.group(2), nested=stmt[pos].nested)]) else m.group(2)
                    _add_val(collected, tainted, m.group(1), val)
                    pos += 1
                elif cm := COMPOUND_ASSIGN_RE.match(stmt[pos].text):
                    tainted.add(cm.group(1))
                    pos += 1
                else:
                    break
            stmt = stmt[pos:]
            if not stmt or stmt[0].operator:
                continue
        name = cmd_name(stmt[0].text, powershell=powershell)
        if name in CD_COMMANDS or name in POPD_COMMANDS:
            cd_stmts.append((name, stmt[1:]))
        elif not powershell and name in (BASH_ASSIGN_BUILTINS | {"printf"}):
            _collect_bash_builtin(name, [t.text for t in stmt[1:] if not t.operator], collected, tainted)
        elif powershell and name in _PS_VAR_BUILTINS:
            args = [t.text for t in stmt[1:] if not t.operator]
            target_var = next((args[i + 1] if a.lower() == "-name" and i + 1 < len(args) else a for i, a in enumerate(args) if a.lower() == "-name" or not a.startswith("-")), "")
            if target_var:
                tainted.add(target_var.lower())
        elif (body := _nested_script(name, stmt, powershell=powershell)) and UNKNOWN not in body:
            repeatable |= _collect_from_tokens(tokenize(body, powershell=powershell), powershell=powershell, collected=collected, tainted=tainted, cd_stmts=cd_stmts, depth=depth + 1)
    return repeatable


def _resolve_env(base_env: dict[str, tuple[str, ...]], collected: dict[str, list[str]], tainted: set[str], *, powershell: bool) -> dict[str, tuple[str, ...]]:
    env = dict(base_env)
    for key, vals in collected.items():
        merged = list(dict.fromkeys((*base_env.get(key, ()), *vals)))
        env[key] = (UNKNOWN,) if (key in tainted or len(merged) > MAX_EXPANSIONS) else tuple(merged)
    for key in tainted:
        env[key] = (UNKNOWN,)
    pwd_key = "pwd" if powershell else "PWD"
    pwd_sentinel = f"{VARIABLE}{pwd_key}{VARIABLE}"
    for _ in range(4):
        changed, lookup = False, {**env, pwd_key: (pwd_sentinel,)}
        for key, vals in list(env.items()):
            if key == pwd_key or vals == (UNKNOWN,):
                continue
            new_vals = [e.replace("\x03", pwd_sentinel) for v in vals for e in (expand_vars(v.replace(pwd_sentinel, "\x03"), lookup, [None], powershell=powershell) if VARIABLE in v else (v,))]
            deduped = (UNKNOWN,) if (any(UNKNOWN in x for x in new_vals) or len(new_vals) > MAX_EXPANSIONS) else tuple(dict.fromkeys(new_vals))
            if deduped != vals:
                env[key], changed = deduped, True
        if not changed:
            break
    return env


def _collect_cd_ops(
    cd_stmts: list[tuple[str, list[Token]]], env: dict[str, tuple[str, ...]], state: CommandState, *, cmd_mode: bool, repeatable: bool
) -> list[tuple[str | None, bool]] | None:
    powershell = state.shell == "powershell"
    cd_ops: list[tuple[str | None, bool]] = []
    pushd_count, popd_count = 0, 0
    for name, raw_args in cd_stmts:
        if name in POPD_COMMANDS:
            popd_count += 1
            if popd_count > pushd_count or repeatable:
                return None
            continue
        push = name in ("pushd", "push-location")
        arg_lists = [expand_vars(t.text, env, state.cwds, powershell=powershell, cmd_mode=cmd_mode) for t in raw_args if not t.operator]
        if any(UNKNOWN in v for vals in arg_lists for v in vals):
            return None
        target = extract_cd_target([vals[0] for vals in arg_lists if vals], shell=state.shell, cmd_mode=cmd_mode)
        if push:
            if target is None or _STACK_ROTATE_RE.match(target):
                return None
            pushd_count += 1
        if target == "-":
            if not cd_ops or repeatable:
                return None
            continue
        targets = next((list(vals) for vals in arg_lists if target is not None and target in vals and len(vals) > 1), [target])
        cd_ops.extend((t, push) for t in targets)
    return cd_ops


def collect_env_and_cwds(tokens: list[Token], state: CommandState, *, cmd_mode: bool) -> tuple[dict[str, tuple[str, ...]], list[Path | None]]:
    powershell = state.shell == "powershell"
    collected, tainted, cd_stmts = {}, set(), []
    repeatable = _collect_from_tokens(tokens, powershell=powershell, collected=collected, tainted=tainted, cd_stmts=cd_stmts, depth=state.depth)
    env = _resolve_env(state.env, collected, tainted, powershell=powershell)
    if not cd_stmts or state.cwds == [None]:
        return env, list(state.cwds)
    cd_ops = _collect_cd_ops(cd_stmts, env, state, cmd_mode=cmd_mode, repeatable=repeatable)
    if cd_ops is None:
        return env, [None]
    cwds = list(state.cwds)
    for _ in range(MAX_CWDS + 1 if repeatable else 1):
        before = len(cwds)
        for target, push in cd_ops:
            nxt = apply_cd_target(target, cwds, shell=state.shell, push=push)
            if nxt is None:
                continue
            if None in nxt:
                return env, [None]
            cwds.extend(p for p in nxt if p not in cwds)
            if len(cwds) > MAX_CWDS:
                return env, [None]
        if len(cwds) == before:
            break
    return env, cwds
