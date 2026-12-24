"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from sk8r.guard.commands.context import normalize_shell_path
from sk8r.guard.commands.handlers import (
    CommandState,
    check_move,
    check_targets,
    unclear_decision,
)
from sk8r.guard.commands.targets import evaluate_command_target
from sk8r.guard.commands.tokens import UNKNOWN
from sk8r.guard.models import GuardDecision

PS_DELETE = frozenset({"remove-item", "ri", "rm", "rmdir", "del", "erase", "rd"})
PS_MOVE = frozenset({"move-item", "mi", "mv", "move"})
PS_RENAME = frozenset({"rename-item", "rni", "ren"})
_PS_SKIP_FLAGS = ("-filter", "-include", "-exclude", "-erroraction", "-ea", "-credential", "-stream")


def _classify_ps_flag(arg: str) -> tuple[str, str | None]:
    flag, has_colon, inline = arg.partition(":")
    low = flag.lower()
    val = inline if has_colon else None
    if low == "-lp" or (len(low) >= 2 and "-path".startswith(low)) or (len(low) >= 3 and "-literalpath".startswith(low)):
        return "path", val
    if (len(low) >= 2 and "-destination".startswith(low)) or (len(low) >= 2 and "-newname".startswith(low)):
        return "dest", val
    if any(len(low) >= 2 and name.startswith(low) for name in _PS_SKIP_FLAGS):
        return "skip", val
    return "switch", val


def check_ps_cmd(name: str, args: list[str], state: CommandState, *, piped: bool) -> GuardDecision | None:
    sources: list[str] = []
    destination: str | None = None
    positional: list[str] = []
    idx = 0
    while idx < len(args):
        arg = args[idx]
        if arg == ",":
            idx += 1
            continue
        if arg.startswith("-") and len(arg) > 1:
            kind, inline = _classify_ps_flag(arg)
            if kind == "path":
                if inline is not None:
                    sources.append(inline)
                elif idx + 1 < len(args) and args[idx + 1] != ",":
                    idx += 1
                    sources.append(args[idx])
                while idx + 2 < len(args) and args[idx + 1] == ",":
                    idx += 2
                    sources.append(args[idx])
            elif kind == "dest":
                if inline is not None:
                    destination = inline
                elif idx + 1 < len(args):
                    idx += 1
                    destination = args[idx]
            elif kind == "skip" and inline is None and idx + 1 < len(args):
                idx += 1
        else:
            positional.append(arg)
        idx += 1
    if name in PS_DELETE:
        targets = sources + positional
        if not targets and piped:
            return unclear_decision("The targets for Remove-Item come through a pipeline and are not clear.")
        return check_targets(targets, state)
    if name in PS_MOVE:
        if not sources and positional:
            if destination is None and len(positional) >= 2:
                sources, destination = positional[:-1], positional[-1]
            else:
                sources = positional
        elif sources and positional:
            if destination is None and len(positional) == 1:
                destination = positional[0]
            else:
                sources.extend(positional)
        if not sources and piped:
            return unclear_decision("The targets for Move-Item come through a pipeline and are not clear.")
        return check_move(sources, destination, state)
    if not sources and positional:
        sources = [positional[0]]
        if destination is None and len(positional) >= 2:
            destination = positional[1]
    elif sources and positional and destination is None:
        destination = positional[0]
    if not sources and piped:
        return unclear_decision("The targets for Rename-Item come through a pipeline and are not clear.")
    issue = check_targets(sources, state)
    if issue is not None or destination is None or not sources:
        return issue
    for src in sources:
        if UNKNOWN in src:
            continue
        for cwd in state.cwds:
            src_path = normalize_shell_path(src, shell=state.shell, cwd=cwd)
            if src_path is not None:
                dst = str(src_path.parent / destination)
                issue = evaluate_command_target(dst, cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=True)
                if issue is not None:
                    return issue
    return None
