"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import fnmatch
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from sk8r.guard.commands import targets as targets_mod
from sk8r.guard.commands.context import ProtectedContext, normalize_shell_path, same_path
from sk8r.guard.commands.targets import GLOB_CHARS, evaluate_command_target
from sk8r.guard.commands.tokens import UNKNOWN
from sk8r.guard.models import GuardDecision

ASSIGN_RE = re.compile(r"^([A-Za-z_]\w*)=(.*)$")
COMPOUND_ASSIGN_RE = re.compile(r"^([A-Za-z_]\w*)(?:\[[^\]]*\])?\+?=.*$")
MAX_TARGET_CHECKS = 1_000
MAX_CWDS = 16
BASH_DELETE = frozenset({"rm", "rmdir", "unlink", "shred"})
BASH_MOVE = frozenset({"mv"})
CMD_DELETE = frozenset({"del", "erase", "rd", "rmdir"})
CMD_MOVE = frozenset({"move", "ren", "rename"})
SHELLS = frozenset({"bash", "sh", "dash", "zsh", "pwsh", "powershell", "cmd", "cmd.exe"})


@dataclass
class CommandState:
    shell: str
    ctx: ProtectedContext
    cwds: list[Path | None]
    env: dict[str, tuple[str, ...]]
    depth: int = 0
    budget: list[int] = field(default_factory=lambda: [0])


def clone_state(state: CommandState, shell: str | None = None, *, cwds: list[Path | None] | None = None) -> CommandState:
    return CommandState(
        shell=state.shell if shell is None else shell,
        ctx=state.ctx,
        cwds=list(state.cwds if cwds is None else cwds),
        env=dict(state.env),
        depth=state.depth + 1,
        budget=state.budget,
    )


def cmd_name(raw: str, *, powershell: bool) -> str:
    cleaned = raw.strip()
    if powershell and "\\" in cleaned:
        cleaned = cleaned.rsplit("\\", 1)[-1]
    elif not powershell and "/" in cleaned:
        cleaned = cleaned.rsplit("/", 1)[-1]
    name = cleaned.lower() if powershell or os.name == "nt" else cleaned
    if os.name == "nt" and name.endswith(".exe"):
        name = name[:-4]
    return name


def unclear_decision(reason: str) -> GuardDecision:
    return GuardDecision(
        allowed=False,
        code="unclear_command_target",
        reason=reason,
        next_step="Write the command again with the full, explicit path.",
    )


def unclear_folder_decision(target: str) -> GuardDecision:
    return GuardDecision(
        allowed=False,
        code="unclear_command_target",
        reason=f"The working folder is not certain for `{target}`.",
        next_step="Use `cd build && rm -rf *`, or name the folder: `rm -rf build/*`.",
        target_path=target,
    )


def check_targets(
    raw_targets: Iterable[str],
    state: CommandState,
    *,
    is_destination: bool = False,
) -> GuardDecision | None:
    multi_cwd = len(state.cwds) > 1
    for raw in raw_targets:
        first_issue: GuardDecision | None = None
        any_safe = False
        for cwd in state.cwds:
            state.budget[0] += 1
            if state.budget[0] > MAX_TARGET_CHECKS:
                return unclear_decision("The command has too many targets to check safely.")
            issue = evaluate_command_target(
                raw, cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=is_destination
            )
            if issue is None:
                any_safe = True
            elif first_issue is None:
                first_issue = issue
            if first_issue is not None and not multi_cwd:
                return first_issue
        if first_issue is not None:
            if multi_cwd and any_safe:
                return unclear_folder_decision(raw)
            return first_issue
    return None


def _is_protected_holder(dst_path: Path, state: CommandState) -> bool:
    return any(same_path(dst_path, holder) for holder in state.ctx.protected_holders) or any(
        same_path(dst_path, gd) for gd in state.ctx.git_dirs
    )


def _check_move_glob_into_dir(src: str, src_name: str, src_parent: str, dst_path: Path, cwd: Path | None, state: CommandState) -> GuardDecision | None:
    src_dir = normalize_shell_path(src_parent, shell=state.shell, cwd=cwd)
    if src_dir is None or not src_dir.is_dir():
        return None
    dst_is_holder = _is_protected_holder(dst_path, state)
    pat = src_name.casefold() if os.name == "nt" else src_name
    try:
        with os.scandir(src_dir) as it:
            for count, entry in enumerate(it):
                if count >= targets_mod.MAX_WILDCARD_ENTRIES:
                    return unclear_decision(f"The wildcard source `{src}` matched too many entries to check safely.")
                match_name = entry.name.casefold() if os.name == "nt" else entry.name
                if not fnmatch.fnmatchcase(match_name, pat):
                    continue
                if not dst_is_holder and not entry.is_dir(follow_symlinks=True) and entry.name.casefold() != "sk8r.toml":
                    continue
                issue = evaluate_command_target(
                    str(dst_path / entry.name), cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=True
                )
                if issue is not None:
                    return issue
    except OSError:
        pass
    return None


def check_move(sources: list[str], destination: str | None, state: CommandState) -> GuardDecision | None:
    issue = check_targets(sources, state, is_destination=False)
    if issue is not None or destination is None:
        return issue
    if UNKNOWN in destination:
        return check_targets([destination], state, is_destination=True)
    for cwd in state.cwds:
        dst_path = normalize_shell_path(destination, shell=state.shell, cwd=cwd)
        if dst_path is not None and (destination.endswith(("/", "\\")) or dst_path.is_dir()):
            issue = evaluate_command_target(destination, cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=True)
            if issue is not None:
                return issue
            for src in sources:
                if UNKNOWN in src:
                    continue
                src_name = re.split(r"[\\/]", src.rstrip("/\\"))[-1]
                if not src_name:
                    continue
                src_parent = src[: max(src.rfind("/"), src.rfind("\\")) + 1] or "."
                if any(ch in src_parent for ch in GLOB_CHARS):
                    if _is_protected_holder(dst_path, state):
                        return unclear_decision(f"The wildcard source `{src}` into `{destination}` is not clear.")
                    continue
                if any(ch in src_name for ch in GLOB_CHARS):
                    issue = _check_move_glob_into_dir(src, src_name, src_parent, dst_path, cwd, state)
                else:
                    issue = evaluate_command_target(
                        str(dst_path / src_name), cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=True
                    )
                if issue is not None:
                    return issue
        else:
            issue = evaluate_command_target(destination, cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=True)
            if issue is not None:
                return issue
    return None


_STACK_ROTATE_RE = re.compile(r"^[+-]\d+$")


def extract_cd_target(args: list[str], *, shell: str, cmd_mode: bool = False) -> str | None:
    if cmd_mode:
        return next((a for a in args if not (a.startswith("/") and "/" not in a[1:])), None)
    if shell != "powershell":
        return next((a for a in args if a == "-" or _STACK_ROTATE_RE.match(a) or not a.startswith("-")), None)
    for idx, arg in enumerate(args):
        if arg == ",":
            continue
        if arg.startswith("-") and len(arg) > 1:
            flag, has_colon, inline = arg.partition(":")
            low = flag.lower()
            if low == "-lp" or "-path".startswith(low) or "-literalpath".startswith(low):
                return inline if has_colon else (args[idx + 1] if idx + 1 < len(args) else None)
        else:
            return arg
    return None


def apply_cd_target(target_raw: str | None, cwds: list[Path | None], *, shell: str, push: bool = False) -> list[Path | None] | None:
    if target_raw is None:
        return [Path.home()] if (shell == "bash" and not push) else None
    if (push and _STACK_ROTATE_RE.match(target_raw)) or UNKNOWN in target_raw:
        return [None]
    return list(dict.fromkeys(normalize_shell_path(target_raw, shell=shell, cwd=c) for c in cwds))


def check_bash_mv(args: list[str], state: CommandState) -> GuardDecision | None:
    target_dir: str | None = None
    no_target_dir = False
    operands: list[str] = []
    idx, stop_flags = 0, False
    while idx < len(args):
        arg = args[idx]
        if not stop_flags and arg == "--":
            stop_flags = True
        elif not stop_flags and arg == "--target-directory":
            idx += 1
            target_dir = args[idx] if idx < len(args) else UNKNOWN
        elif not stop_flags and arg.startswith("--target-directory="):
            target_dir = arg.split("=", 1)[1]
        elif not stop_flags and arg == "--no-target-directory":
            no_target_dir = True
        elif not stop_flags and arg == "--suffix":
            idx += 1
        elif not stop_flags and arg.startswith("-") and not arg.startswith("--") and len(arg) > 1:
            flags = arg[1:]
            if "T" in flags:
                no_target_dir = True
            if "t" in flags:
                rest = flags[flags.index("t") + 1 :]
                target_dir = rest if rest else (args[idx + 1] if idx + 1 < len(args) else UNKNOWN)
                if not rest:
                    idx += 1
            elif flags.endswith("S"):
                idx += 1
        elif not stop_flags and arg.startswith("--"):
            pass
        else:
            operands.append(arg)
        idx += 1
    if target_dir is not None:
        return check_move(operands, target_dir, state)
    if len(operands) < 2:
        return check_targets(operands, state)
    if no_target_dir:
        issue = check_targets(operands[:-1], state)
        return issue or check_targets([operands[-1]], state, is_destination=True)
    return check_move(operands[:-1], operands[-1], state)
