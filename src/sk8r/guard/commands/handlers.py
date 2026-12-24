"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from sk8r.guard.commands.context import ProtectedContext, normalize_shell_path
from sk8r.guard.commands.targets import evaluate_command_target
from sk8r.guard.commands.tokens import UNKNOWN
from sk8r.guard.models import GuardDecision

_ASSIGN_RE = re.compile(r"^([A-Za-z_]\w*)=(.*)$")
_BASH_DELETE = frozenset({"rm", "rmdir", "unlink", "shred"})
_BASH_MOVE = frozenset({"mv"})
_PS_DELETE = frozenset({"remove-item", "ri", "rm", "rmdir", "del", "erase", "rd"})
_PS_MOVE = frozenset({"move-item", "mi", "mv", "move"})
_PS_RENAME = frozenset({"rename-item", "rni", "ren"})
_CMD_DELETE = frozenset({"del", "erase", "rd", "rmdir"})
_CMD_MOVE = frozenset({"move", "ren", "rename"})
_SHELLS = frozenset({"bash", "sh", "dash", "zsh", "pwsh", "powershell", "cmd", "cmd.exe"})
_PS_VALUE_FLAGS = frozenset(
    {"-path", "-literalpath", "-destination", "-newname", "-filter", "-include", "-exclude", "-erroraction", "-ea"}
)
_WRAPPER_ARG_FLAGS = {
    "sudo": frozenset({"-u", "-g", "-C", "-h", "-p", "-r", "-t"}),
    "env": frozenset({"-u", "-C", "-S"}),
    "nice": frozenset({"-n"}),
    "ionice": frozenset({"-c", "-n", "-p", "-P", "-u"}),
    "stdbuf": frozenset({"-i", "-o", "-e"}),
}


@dataclass
class _CommandState:
    shell: str
    ctx: ProtectedContext
    cwds: list[Path | None]
    env: dict[str, tuple[str, ...]]
    depth: int = 0


def _cmd_name(raw: str, *, powershell: bool) -> str:
    cleaned = raw.strip()
    if powershell and "\\" in cleaned:
        cleaned = cleaned.rsplit("\\", 1)[-1]
    elif not powershell and "/" in cleaned:
        cleaned = cleaned.rsplit("/", 1)[-1]
    name = cleaned.lower() if powershell or os.name == "nt" else cleaned
    if os.name == "nt" and name.endswith(".exe"):
        name = name[:-4]
    return name


def _unclear_decision(reason: str) -> GuardDecision:
    return GuardDecision(
        allowed=False,
        code="unclear_command_target",
        reason=reason,
        next_step="Write the command again with the full, explicit path.",
    )


def _check_targets(
    raw_targets: Iterable[str],
    state: _CommandState,
    *,
    is_destination: bool = False,
) -> GuardDecision | None:
    for raw in raw_targets:
        for cwd in state.cwds:
            issue = evaluate_command_target(
                raw, cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=is_destination
            )
            if issue is not None:
                return issue
    return None


def _check_move(sources: list[str], destination: str | None, state: _CommandState) -> GuardDecision | None:
    issue = _check_targets(sources, state, is_destination=False)
    if issue is not None or destination is None:
        return issue
    if UNKNOWN in destination:
        return _check_targets([destination], state, is_destination=True)
    for cwd in state.cwds:
        dst_path = normalize_shell_path(destination, shell=state.shell, cwd=cwd)
        if dst_path is not None and (destination.endswith(("/", "\\")) or dst_path.is_dir()):
            for src in sources:
                if UNKNOWN in src:
                    continue
                src_name = re.split(r"[\\/]", src.rstrip("/\\"))[-1]
                if src_name:
                    issue = evaluate_command_target(
                        str(dst_path / src_name), cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=True
                    )
                    if issue is not None:
                        return issue
        else:
            issue = evaluate_command_target(
                destination, cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=True
            )
            if issue is not None:
                return issue
    return None


def _check_bash_mv(args: list[str], state: _CommandState) -> GuardDecision | None:
    target_dir: str | None = None
    no_target_dir = False
    operands: list[str] = []
    idx, stop_flags = 0, False
    while idx < len(args):
        arg = args[idx]
        if not stop_flags and arg == "--":
            stop_flags = True
        elif not stop_flags and arg in ("-t", "--target-directory"):
            idx += 1
            target_dir = args[idx] if idx < len(args) else UNKNOWN
        elif not stop_flags and arg.startswith("--target-directory="):
            target_dir = arg.split("=", 1)[1]
        elif not stop_flags and arg in ("-T", "--no-target-directory"):
            no_target_dir = True
        elif not stop_flags and arg.startswith("-") and len(arg) > 1:
            if arg in ("-S", "--suffix", "--backup"):
                idx += 1
        else:
            operands.append(arg)
        idx += 1
    if target_dir is not None:
        return _check_move(operands, target_dir, state)
    if len(operands) < 2:
        return _check_targets(operands, state)
    if no_target_dir:
        issue = _check_targets(operands[:-1], state)
        return issue or _check_targets([operands[-1]], state, is_destination=True)
    return _check_move(operands[:-1], operands[-1], state)


def _check_find(args: list[str], state: _CommandState) -> GuardDecision | None:
    starts: list[str] = []
    idx = 0
    while idx < len(args) and not args[idx].startswith(("-", "(", "!")):
        starts.append(args[idx])
        idx += 1
    if not starts:
        starts = ["."]
    destructive = False
    while idx < len(args):
        token = args[idx]
        if token == "-delete":
            destructive = True
        elif token in ("-exec", "-execdir", "-ok", "-okdir") and idx + 1 < len(args):
            inner = _cmd_name(args[idx + 1], powershell=False)
            if inner in _BASH_DELETE or inner in _BASH_MOVE:
                destructive = True
        idx += 1
    return _check_targets(starts, state) if destructive else None


def _check_ps_cmd(name: str, args: list[str], state: _CommandState, *, piped: bool) -> GuardDecision | None:
    sources: list[str] = []
    destination: str | None = None
    positional: list[str] = []
    idx = 0
    while idx < len(args):
        arg = args[idx]
        low = arg.lower()
        if low in ("-path", "-literalpath") and idx + 1 < len(args):
            idx += 1
            sources.append(args[idx])
        elif low in ("-destination", "-newname") and idx + 1 < len(args):
            idx += 1
            destination = args[idx]
        elif low in _PS_VALUE_FLAGS and idx + 1 < len(args):
            idx += 1
        elif low.startswith("-") and len(low) > 1:
            pass
        else:
            positional.append(arg)
        idx += 1
    if name in _PS_DELETE:
        targets = sources + positional
        if not targets and piped:
            return _unclear_decision("The targets for Remove-Item come through a pipeline and are not clear.")
        return _check_targets(targets, state)
    if name in _PS_MOVE:
        if not sources and positional:
            if destination is None and len(positional) >= 2:
                sources, destination = positional[:-1], positional[-1]
            else:
                sources = positional
        if not sources and piped:
            return _unclear_decision("The targets for Move-Item come through a pipeline and are not clear.")
        return _check_move(sources, destination, state)
    if not sources and positional:
        sources = [positional[0]]
        if destination is None and len(positional) >= 2:
            destination = positional[1]
    if not sources and piped:
        return _unclear_decision("The targets for Rename-Item come through a pipeline and are not clear.")
    issue = _check_targets(sources, state)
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


def _unwrap_command(words: list[str], state: _CommandState) -> tuple[list[str], GuardDecision | None]:
    idx = 0
    while idx < len(words):
        word = words[idx]
        if state.shell == "bash" and _ASSIGN_RE.match(word):
            idx += 1
            continue
        if state.shell == "powershell" and word in ("&", "."):
            idx += 1
            continue
        low = _cmd_name(word, powershell=state.shell == "powershell")
        if low in ("command", "nohup", "time", "exec", "builtin"):
            idx += 1
            while idx < len(words) and words[idx].startswith("-"):
                idx += 1
            continue
        if low in _WRAPPER_ARG_FLAGS:
            arg_flags = _WRAPPER_ARG_FLAGS[low]
            idx += 1
            while idx < len(words):
                cur = words[idx]
                if cur in arg_flags:
                    idx += 2
                elif cur.startswith("-") or (low == "env" and _ASSIGN_RE.match(cur)):
                    idx += 1
                else:
                    break
            continue
        if low == "timeout":
            idx += 1
            while idx < len(words) and words[idx].startswith("-"):
                idx += 2 if words[idx] in ("-s", "-k") else 1
            if idx < len(words):
                idx += 1
            continue
        if low == "xargs":
            idx += 1
            while idx < len(words) and words[idx].startswith("-"):
                idx += 2 if words[idx] in ("-I", "-n", "-P", "-d", "-L", "-s") else 1
            if idx < len(words):
                inner = _cmd_name(words[idx], powershell=False)
                if inner in _BASH_DELETE or inner in _BASH_MOVE:
                    return [], _unclear_decision(f"Targets passed through `xargs {inner}` are not clear.")
            return [], None
        break
    return words[idx:], None
