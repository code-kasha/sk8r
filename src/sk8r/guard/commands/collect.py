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

from sk8r.guard.commands import expand, handlers, ps_handlers, statements, wrappers
from sk8r.guard.commands.tokens import DEFAULT_SEP, UNKNOWN, VARIABLE, Token, tokenize

CD_COMMANDS = frozenset({"cd", "chdir", "set-location", "sl", "pushd", "push-location"})
POPD_COMMANDS = frozenset({"popd", "pop-location"})
_TAINT_BUILTINS = frozenset({"read", "mapfile", "readarray", "unset", "getopts"})
_DECL_BUILTINS = frozenset({"export", "readonly", "local", "typeset", "declare"})
BASH_ASSIGN_BUILTINS = _TAINT_BUILTINS | _DECL_BUILTINS
_SAME_SHELL_WRAPPERS = frozenset({"command", "builtin", "time", "exec"})
_PS_REASSIGN_RE = re.compile(rf"^[-+*/%]?=|{VARIABLE}[-+*/%]?=")
_PS_VAR_BUILTINS = frozenset({
    "set-variable", "sv", "set", "new-variable", "nv",
    "clear-variable", "clv", "remove-variable", "rv",
})
_BRACE_TAINT_RE = re.compile(rf"{VARIABLE}([A-Za-z_]\w*){DEFAULT_SEP}{UNKNOWN}{VARIABLE}")
_BASH_REPEAT = frozenset({"for", "while", "until", "function", "trap"})
_INDIRECT_CALLS = frozenset({"function", "filter", "eval", "trap", "iex", "invoke-expression"})
_PS_REPEAT = frozenset({"for", "foreach", "foreach-object", "%", "while", "do", "function", "filter", "trap"})


def _has_repeatable(tokens: list[Token], *, powershell: bool) -> bool:
    kws = _PS_REPEAT if powershell else _BASH_REPEAT
    for tok in tokens:
        if not tok.operator and (tok.text.lower() if powershell else tok.text) in kws:
            return True
        if tok.operator and powershell and tok.text in ("{", "&"):
            return True
    return has_indirect_calls(tokens, powershell=powershell)


def has_indirect_calls(tokens: list[Token], *, powershell: bool) -> bool:
    for i, tok in enumerate(tokens):
        if not tok.operator and (tok.text.lower() if powershell else tok.text) in _INDIRECT_CALLS:
            return True
        if (
            tok.operator and not powershell and tok.text == "("
            and i + 1 < len(tokens) and tokens[i + 1].operator and tokens[i + 1].text == ")"
        ):
            return True
    return False


def _resolve_env(
    base_env: dict[str, tuple[str, ...]],
    collected: dict[str, list[str]],
    tainted: set[str],
    cwds: list[Path | None],
    *,
    powershell: bool,
) -> dict[str, tuple[str, ...]]:
    env = dict(base_env)
    for key in set(collected) | tainted:
        merged = list(dict.fromkeys((*base_env.get(key, ()), *collected.get(key, ()))))
        env[key] = (UNKNOWN,) if (key in tainted or len(merged) > expand.MAX_EXPANSIONS) else tuple(merged)
    pwd_key = "pwd" if powershell else "PWD"
    pwd_vals = tuple(dict.fromkeys(str(c) if c is not None else UNKNOWN for c in cwds))
    env[pwd_key] = (UNKNOWN,) if UNKNOWN in pwd_vals else pwd_vals
    for _ in range(4):
        changed = False
        for key, vals in list(env.items()):
            if key == pwd_key or vals == (UNKNOWN,):
                continue
            new_vals = [
                e for v in vals
                for e in (expand.expand_vars(v, env, cwds, powershell=powershell) if VARIABLE in v else (v,))
            ]
            too_big = any(UNKNOWN in x for x in new_vals) or len(new_vals) > expand.MAX_EXPANSIONS
            deduped = (UNKNOWN,) if too_big else tuple(dict.fromkeys(new_vals))
            if deduped != vals:
                env[key], changed = deduped, True
        if not changed:
            break
    for key, vals in list(env.items()):
        if any(VARIABLE in v for v in vals):
            env[key] = (UNKNOWN,)
    return env


def _expand_cwds(
    cd_stmts: list[tuple[str, list[Token]]],
    env: dict[str, tuple[str, ...]],
    base_cwds: list[Path | None],
    cur_cwds: list[Path | None],
    *,
    shell: str,
    cmd_mode: bool,
    repeatable: bool,
) -> list[Path | None]:
    powershell = shell == "powershell"
    cd_ops: list[tuple[str | None, bool]] = []
    pushd_count = popd_count = 0
    for name, raw_args in cd_stmts:
        if name in POPD_COMMANDS:
            popd_count += 1
            if popd_count > pushd_count or repeatable:
                return [None]
            continue
        push = name in ("pushd", "push-location")
        arg_lists = [
            expand.expand_vars(t.text, env, cur_cwds, powershell=powershell, cmd_mode=cmd_mode)
            for t in raw_args if not t.operator
        ]
        if any(UNKNOWN in v for vals in arg_lists for v in vals):
            return [None]
        target = handlers.extract_cd_target(
            [vals[0] for vals in arg_lists if vals], shell=shell, cmd_mode=cmd_mode
        )
        if push and (target is None or handlers.STACK_ROTATE_RE.match(target)):
            return [None]
        pushd_count += int(push)
        if target == "-":
            if not cd_ops or repeatable:
                return [None]
            continue
        targets = next(
            (list(v) for v in arg_lists if target is not None and target in v and len(v) > 1), [target]
        )
        cd_ops.extend((t, push) for t in targets)
    cwds = list(base_cwds)
    for _ in range(handlers.MAX_CWDS + 1 if repeatable else 1):
        before = len(cwds)
        for target, push in cd_ops:
            nxt = handlers.apply_cd_target(target, cwds, shell=shell, push=push)
            if nxt is None:
                continue
            new = [p for p in nxt if p not in cwds]
            if None in nxt or len(cwds) + len(new) > handlers.MAX_CWDS:
                return [None]
            cwds.extend(new)
        if len(cwds) == before:
            break
    return cwds


def collect_env_and_cwds(
    tokens: list[Token], state: handlers.CommandState, *, cmd_mode: bool
) -> tuple[dict[str, tuple[str, ...]], list[Path | None]]:
    powershell = state.shell == "powershell"
    collected: dict[str, list[str]] = {}
    tainted: set[str] = set()
    cd_stmts: list[tuple[str, list[Token]]] = []
    unsure: set[str] = set()
    join_env = {k: v for k, v in state.env.items() if k != "null"}
    pwd_placeholder: list[Path | None] = [Path(f"{VARIABLE}pwd{VARIABLE}")]

    def _add(name: str, val: str) -> None:
        tainted.add(name) if UNKNOWN in val else collected.setdefault(name, []).append(val)

    def _add_ps(var_name: str, rhs: list[Token], *, allow_join: bool = False) -> None:
        if not var_name:
            return
        if rhs and expand.is_ps_literal_list(rhs):
            for tok in rhs:
                if not tok.operator:
                    _add(var_name, tok.text)
        elif allow_join and rhs and (
            joined := ps_handlers.eval_join_path(rhs, join_env, pwd_placeholder)
        ) is not None:
            for val in joined:
                _add(var_name, val)
        else:
            tainted.add(var_name)

    def _walk(cur_tokens: list[Token], depth: int) -> bool:
        if depth >= 4:
            return True
        rep = _has_repeatable(cur_tokens, powershell=powershell)
        for tok in cur_tokens:
            if not tok.operator and DEFAULT_SEP in tok.text:
                tainted.update(m.group(1) for m in _BRACE_TAINT_RE.finditer(tok.text))
        prev_sep = ""
        for item in statements.iter_statements(cur_tokens, powershell=powershell):
            stmt, called, prev_sep = item.tokens, prev_sep == "&", item.sep
            if powershell and called and stmt and stmt[0].operator:
                unsure.update(("values", "folder"))
            if item.kind == "bash_header":
                if len(stmt) >= 2 and stmt[0].text in ("for", "select") and not stmt[1].operator:
                    if len(stmt) >= 3 and not stmt[2].operator and stmt[2].text == "in":
                        for tok in stmt[3:]:
                            if not tok.operator:
                                for val in (expand.expand_braces(tok.text) if tok.has_brace else (tok.text,)):
                                    _add(stmt[1].text, val)
                    else:
                        tainted.add(stmt[1].text)
                continue
            if item.kind == "ps_foreach":
                values = statements.unwrap_ps_group(stmt[1:]) or stmt[1:]
                _add_ps(stmt[0].text.strip(VARIABLE).lower() if stmt else "", values)
                continue
            if item.kind == "ps_cond" and stmt:
                rep |= _walk(stmt, depth + 1)
                continue
            if item.kind != "cmd" or not stmt or stmt[0].operator:
                continue
            if powershell and stmt[0].text.startswith(VARIABLE):
                unsure.update("values" for t in stmt[2:] if not t.operator and _PS_REASSIGN_RE.search(t.text))
            if powershell and (parsed := ps_handlers.split_ps_assign(stmt)) is not None:
                var_name, op, rhs = parsed
                unwrapped = (statements.unwrap_ps_group(rhs) or rhs) if op == "=" else []
                _add_ps(var_name, unwrapped, allow_join=True)
                continue
            if not powershell:
                pos = 0
                while pos < len(stmt) and not stmt[pos].operator:
                    if m := handlers.ASSIGN_RE.match(stmt[pos].text):
                        parts = statements.single_nested_parts(m.group(2), stmt[pos].nested)
                        mk = (
                            bool(parts)
                            and handlers.cmd_name(parts[0], powershell=False) == "mktemp"
                            and not any(p == "-p" or p.startswith("--tmpdir") for p in parts[1:])
                        )
                        val = str(Path(tempfile.gettempdir()) / "__sk8r_mktemp__") if mk else m.group(2)
                        _add(m.group(1), val)
                    elif cm := handlers.COMPOUND_ASSIGN_RE.match(stmt[pos].text):
                        tainted.add(cm.group(1))
                    else:
                        break
                    pos += 1
                stmt = stmt[pos:]
                if not stmt or stmt[0].operator:
                    continue
            name = handlers.cmd_name(stmt[0].text, powershell=powershell)
            while not powershell and name in _SAME_SHELL_WRAPPERS and len(stmt) > 1:
                stmt = stmt[1:]
                name = handlers.cmd_name(stmt[0].text, powershell=False)
                if name.startswith("-"):
                    name = "command"
            args = [t.text for t in stmt[1:] if not t.operator]
            if name in CD_COMMANDS or name in POPD_COMMANDS:
                cd_stmts.append((name, stmt[1:]))
            elif not powershell and name in _TAINT_BUILTINS:
                tainted.update(a for a in args if not a.startswith("-") and a.isidentifier())
                unsure.update("values" for a in args if VARIABLE in a)
            elif not powershell and name == "printf":
                for i, a in enumerate(args):
                    tgt = args[i + 1] if (a == "-v" and i + 1 < len(args)) else (
                        a[2:] if a.startswith("-v") else ""
                    )
                    if tgt.isidentifier():
                        tainted.add(tgt)
                    elif tgt:
                        unsure.add("values")
            elif not powershell and name in _DECL_BUILTINS:
                tricky = any(a.startswith("-") and a not in ("--", "-x", "-g") for a in args)
                for a in args:
                    if VARIABLE in a.split("=", 1)[0] or (a.startswith("-") and "n" in a):
                        unsure.add("values")
                    if a.startswith("-"):
                        continue
                    if not tricky and (m := handlers.ASSIGN_RE.match(a)):
                        _add(m.group(1), m.group(2))
                    elif cm := handlers.COMPOUND_ASSIGN_RE.match(a):
                        tainted.add(cm.group(1))
                    elif tricky and a.isidentifier():
                        tainted.add(a)
            elif powershell and name in _PS_VAR_BUILTINS:
                unsure.add("values")
            elif (
                (body := wrappers.extract_inline_script(name, args, powershell=powershell))
                and UNKNOWN not in body
            ):
                if VARIABLE in body and name != "trap":
                    unsure.update(("values", "folder"))
                rep |= _walk(tokenize(body, powershell=powershell), depth + 1)
        return rep

    repeatable = _walk(tokens, state.depth)
    if not powershell and ("IFS" in tainted or any(collected.get("IFS", ()))):
        tainted.update(collected)
    if "values" in unsure:
        tainted.update(collected, (k for k in state.env if k.lower() not in ("pwd", "null", "true", "false")))
    cwds: list[Path | None] = [None] if "folder" in unsure else list(state.cwds)
    env = _resolve_env(state.env, collected, tainted, cwds, powershell=powershell)
    if not cd_stmts or cwds == [None]:
        return env, cwds
    if not powershell and ("CDPATH" in collected or "CDPATH" in tainted):
        return env, [None]
    for _ in range(2):
        next_cwds = _expand_cwds(
            cd_stmts, env, state.cwds, cwds, shell=state.shell, cmd_mode=cmd_mode, repeatable=repeatable
        )
        if next_cwds == cwds:
            break
        cwds = next_cwds
        env = _resolve_env(state.env, collected, tainted, cwds, powershell=powershell)
    return env, cwds
