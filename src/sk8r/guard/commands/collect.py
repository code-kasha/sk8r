"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
import tempfile
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

from sk8r.guard.commands import (
    blocks,
    child_env,
    cmd_parse,
    expand,
    handlers,
    ps_handlers,
    statements,
    wrappers,
)
from sk8r.guard.commands.resolve import POPD_COMMANDS, expand_cwds, resolve_env
from sk8r.guard.commands.tokens import DEFAULT_SEP, UNKNOWN, VARIABLE, Token, tokenize

CD_COMMANDS = frozenset({"cd", "chdir", "set-location", "sl", "pushd", "push-location"})
_TAINT_BUILTINS = frozenset({"read", "mapfile", "readarray", "unset", "getopts"})
_DECL_BUILTINS = frozenset({"export", "readonly", "local", "typeset", "declare"})
_CMD_GIT_SET_RE = re.compile(r"(?i)(git_\w+)[= ]?(.*)", re.DOTALL)
EXPORTING_COMMANDS = frozenset({"export", "declare", "typeset", "local", "set"})
BASH_ASSIGN_BUILTINS = _TAINT_BUILTINS | _DECL_BUILTINS
_SAME_SHELL_WRAPPERS = frozenset({"command", "builtin", "time", "exec"})
_PS_REASSIGN_RE = re.compile(rf"^[-+*/%]?=|{VARIABLE}[-+*/%]?=")
_MAYBE_SEPS = frozenset({"&&", "||", "|", "|&"})
_OWN_PROCESS_SEPS = frozenset({"|", "|&", "&"})
_PS_VAR_BUILTINS = frozenset({
    "set-variable", "sv", "set", "new-variable", "nv",
    "clear-variable", "clv", "remove-variable", "rv",
})
_BRACE_TAINT_RE = re.compile(rf"{VARIABLE}([A-Za-z_]\w*){DEFAULT_SEP}{UNKNOWN}{VARIABLE}")


def collect_env_and_cwds(
    tokens: list[Token], state: handlers.CommandState, *, cmd_mode: bool
) -> tuple[dict[str, tuple[str, ...]], list[Path | None], blocks.LoopValues]:
    powershell = state.shell == "powershell"
    collected: dict[str, list[str]] = {}
    tainted: set[str] = set()
    cd_stmts: list[tuple[str, list[Token]]] = []
    changes: list[tuple[str, list[Token], int | None]] = []
    unsure: set[str] = set()
    join_env = {k: v for k, v in state.env.items() if k != "null"}
    pwd_placeholder: list[Path | None] = [Path(f"{VARIABLE}pwd{VARIABLE}")]

    loop_values = blocks.LoopValues({id(tok): i for i, tok in enumerate(tokens)})
    position: int | None = None
    assigned: list[tuple[str, str, int | None]] = []

    def _add(name: str, val: str) -> None:
        tainted.add(name) if UNKNOWN in val else collected.setdefault(name, []).append(val)
        assigned.append((name, val, position))
        if state.exported.get(child_env.ALL_NAMES):
            state.exported[name] = True

    def _add_unset(name: str) -> None:
        if name not in collected and name not in state.env:
            collected[name] = [""]

    follows_order = not blocks.has_indirect_calls(tokens, powershell=powershell)

    def _certain_in(name: str, body: blocks.LoopBody) -> None:
        if name not in collected and name not in state.env:
            loop_values.may_be_empty.add(name)
        loop_values.bodies.setdefault(name, []).append(body)
        if position is not None and loop_values.exports_all(position):
            loop_values.exports.setdefault(name, []).append(body)

    def _reach(scan: blocks.BlockScan, before: str, sep: str, *, joined: bool) -> blocks.LoopBody | None:
        if position is None or sep in _OWN_PROCESS_SEPS or before in ("||", "|", "|&"):
            return None
        return blocks.chain_from(tokens, position) if joined else blocks.rest_of_block(scan, position)

    def _set(name: str, *, maybe: bool, chain: blocks.LoopBody | None, is_top: bool) -> None:
        if maybe and chain is not None:
            _certain_in(name, chain)
        elif maybe and is_top and name not in collected and name not in state.env:
            loop_values.may_be_empty.add(name)
        elif maybe and not is_top:
            _add_unset(name)
        elif not maybe and position is not None and follows_order:
            _certain_in(name, blocks.LoopBody(position, len(tokens), True))

    def _add_loop(name: str, header: Token, scan: blocks.BlockScan, *, maybe: bool, is_top: bool) -> None:
        body = scan.loops.get(id(header))
        certain = not maybe and body is not None and body.keeps_value
        if not is_top or body is None:
            if not certain:
                _add_unset(name)
        elif not certain or follows_order:
            _certain_in(name, replace(body, end=len(tokens)) if certain else body)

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
        nonlocal position
        if depth >= 4:
            return True
        rep = blocks.has_repeatable(cur_tokens, powershell=powershell)
        for tok in cur_tokens:
            if not powershell and not tok.operator and DEFAULT_SEP in tok.text:
                tainted.update(m.group(1) for m in _BRACE_TAINT_RE.finditer(tok.text))
        prev_sep = ""
        is_top = cur_tokens is tokens
        scan = blocks.scan_blocks(cur_tokens, powershell=powershell)
        for item in statements.iter_statements(cur_tokens, powershell=powershell, cmd_mode=cmd_mode):
            stmt, before = (cmd_parse.strip_cmd_control(item.tokens) if cmd_mode else item.tokens), prev_sep
            called, prev_sep = before == "&", item.sep
            if item.kind == "op" and item.sep == "\n" and before in _MAYBE_SEPS:
                prev_sep = before
            if is_top and stmt:
                position = loop_values.positions[id(stmt[0])]
            joins = not powershell and is_top and item.sep in _MAYBE_SEPS and position is not None
            background = joins and blocks.in_background(tokens, scan.levels, position or 0)
            maybe = (
                before in _MAYBE_SEPS or any(id(tok) in scan.inside for tok in stmt[:1])
                or background or (not powershell and item.sep in _OWN_PROCESS_SEPS)
            )
            chain = _reach(scan, before, item.sep, joined=background or before == "&&") if is_top else None
            if powershell and called and stmt and stmt[0].operator:
                unsure.update(("values", "folder"))
            if item.kind == "bash_header":
                if len(stmt) >= 2 and stmt[0].text in ("for", "select") and not stmt[1].operator:
                    _add_loop(stmt[1].text, stmt[0], scan, maybe=maybe, is_top=is_top)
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
                if stmt:
                    name = stmt[0].text.strip(VARIABLE).lower()
                    _add_loop(name, stmt[0], scan, maybe=maybe, is_top=is_top)
                    _add_ps(name, values)
                continue
            if item.kind == "ps_cond" and stmt:
                rep |= _walk(stmt, depth + 1)
                continue
            if item.kind != "cmd" or not stmt or stmt[0].operator:
                continue
            if powershell and stmt[0].text.startswith(VARIABLE):
                unsure.update("values" for t in stmt[2:] if not t.operator and not t.quoted and _PS_REASSIGN_RE.search(t.text))
            if powershell and (parsed := ps_handlers.split_ps_assign(stmt)) is not None:
                var_name, op, rhs = parsed
                if is_top or maybe:
                    _set(var_name, maybe=maybe, chain=chain, is_top=is_top)
                if item.sep in _OWN_PROCESS_SEPS:
                    tainted.add(var_name)
                unwrapped = (statements.unwrap_ps_group(rhs) or rhs) if op == "=" else []
                _add_ps(var_name, unwrapped, allow_join=True)
                continue
            if not powershell:
                pos, names = 0, []
                while pos < len(stmt) and not stmt[pos].operator:
                    if m := handlers.ASSIGN_RE.match(stmt[pos].text):
                        parts = statements.single_nested_parts(m.group(2), stmt[pos].nested)
                        mk = (
                            bool(parts)
                            and handlers.cmd_name(parts[0], powershell=False) == "mktemp"
                            and not any(p == "-p" or p.startswith("--tmpdir") for p in parts[1:])
                        )
                        val = expand.shell_path(
                            Path(tempfile.gettempdir()) / "__sk8r_mktemp__", powershell=False
                        ) if mk else m.group(2)
                        names.append(m.group(1))
                        if is_top or maybe:
                            _set(m.group(1), maybe=maybe, chain=chain, is_top=is_top)
                        _add(m.group(1), val)
                    elif cm := handlers.COMPOUND_ASSIGN_RE.match(stmt[pos].text):
                        tainted.add(cm.group(1))
                    else:
                        break
                    pos += 1
                stmt = stmt[pos:]
                if not stmt or stmt[0].operator:
                    continue
                for key in names:
                    collected.setdefault(key, []).append("")
            name = handlers.cmd_name(stmt[0].text, powershell=powershell)
            while not powershell and name in _SAME_SHELL_WRAPPERS and len(stmt) > 1:
                stmt = stmt[1:]
                name = handlers.cmd_name(stmt[0].text, powershell=False)
                if name.startswith("-"):
                    name = "command"
            args = [
                t.text for prev, t in pairwise(stmt)
                if not t.operator and not (prev.operator and prev.text.endswith(("<", ">")))
            ]
            if not powershell and name in EXPORTING_COMMANDS:
                names = child_env.exported_names(name, args)
                if maybe or not is_top or position is None or not follows_order:
                    state.exported.update({key: sure and not maybe for key, sure in names.items()})
                    reach, stop = chain, None
                else:
                    state.exported.update(dict.fromkeys(names, False))
                    reach, stop = blocks.LoopBody(position, len(tokens), True), position
                for key, sure in names.items():
                    if not sure:
                        loop_values.end_exports(key, stop)
                    elif reach is not None:
                        loop_values.exports.setdefault(key, []).append(reach)
            if name in CD_COMMANDS or name in POPD_COMMANDS:
                changes.append((name, stmt[1:], position))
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
                    if VARIABLE in a.split("=", 1)[0] or (
                        name not in ("export", "readonly") and a.startswith("-") and "n" in a
                    ):
                        unsure.add("values")
                    if a.startswith("-"):
                        continue
                    if not tricky and (m := handlers.ASSIGN_RE.match(a)):
                        if is_top or maybe:
                            _set(m.group(1), maybe=maybe, chain=chain, is_top=is_top)
                        _add(m.group(1), m.group(2))
                    elif cm := handlers.COMPOUND_ASSIGN_RE.match(a):
                        tainted.add(cm.group(1))
                    elif tricky and a.isidentifier():
                        tainted.add(a)
            elif cmd_mode and name == "set" and (git_value := _CMD_GIT_SET_RE.match(" ".join(args))):
                _add(f"env:{git_value[1].lower()}", git_value[2])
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
    for name, val, place in assigned:
        if (emptied := loop_values.without_values(val, place)) != val and name in collected:
            collected[name].append(emptied)
    for name, words, place in changes:
        without = [replace(t, text=loop_values.without_values(t.text, place)) for t in words]
        cd_stmts.extend([(name, words)] if without == words else [(name, words), (name, without)])
    if not powershell and ("IFS" in tainted or any(collected.get("IFS", ()))):
        tainted.update(collected)
    if "values" in unsure:
        tainted.update(collected, (k for k in state.env if k.lower() not in ("pwd", "null", "true", "false")))
    cwds: list[Path | None] = [None] if "folder" in unsure else list(state.cwds)
    env = resolve_env(state.env, collected, tainted, cwds, powershell=powershell)
    if not cd_stmts or cwds == [None]:
        return env, cwds, loop_values
    if not powershell and ("CDPATH" in collected or "CDPATH" in tainted):
        return env, [None], loop_values
    for _ in range(2):
        next_cwds = expand_cwds(
            cd_stmts, env, state.cwds, cwds, shell=state.shell, cmd_mode=cmd_mode, repeatable=repeatable
        )
        if next_cwds == cwds:
            break
        cwds = next_cwds
        env = resolve_env(state.env, collected, tainted, cwds, powershell=powershell)
    return env, cwds, loop_values
