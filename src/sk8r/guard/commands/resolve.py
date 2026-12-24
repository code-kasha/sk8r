"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from pathlib import Path

from sk8r.guard.commands import expand, handlers
from sk8r.guard.commands.tokens import UNKNOWN, VARIABLE, Token

POPD_COMMANDS = frozenset({"popd", "pop-location"})


def resolve_env(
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
    pwd_vals = tuple(dict.fromkeys(
        expand.shell_path(c, powershell=powershell) if c is not None else UNKNOWN for c in cwds
    ))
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


def expand_cwds(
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
