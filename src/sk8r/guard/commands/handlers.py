"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6, Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-27
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

from sk8r.guard.commands import targets as targets_mod
from sk8r.guard.commands.context import ProtectedContext, normalize_shell_path, same_path
from sk8r.guard.commands.targets import (
    GLOB_CHARS,
    cached_dir_entries,
    evaluate_command_target,
    match_seg,
    unclear_decision,
    unclear_folder_decision,
)
from sk8r.guard.commands.token_helpers import norm_ps_dash
from sk8r.guard.commands.tokens import UNKNOWN
from sk8r.guard.models import GuardDecision

ASSIGN_RE = re.compile(r"^([A-Za-z_]\w*)=(.*)$")
COMPOUND_ASSIGN_RE = re.compile(r"^([A-Za-z_]\w*)(?:\[[^\]]*\])?\+?=.*$")
STACK_ROTATE_RE = re.compile(r"^[+-]\d+$")
MAX_TARGET_CHECKS = 1_000
MAX_CWDS = 16
BASH_DELETE = frozenset({"rm", "rmdir", "unlink", "shred"})
BASH_MOVE = frozenset({"mv"})
CMD_DELETE = frozenset({"del", "erase", "rd", "rmdir"})
CMD_MOVE = frozenset({"move", "ren", "rename"})
SHELLS = frozenset({"bash", "sh", "dash", "zsh", "pwsh", "powershell", "cmd", "cmd.exe"})
_XARGS_REQUIRED = frozenset({
    "--arg-file", "--delimiter", "--max-args", "--max-chars", "--max-procs", "--process-slot-var",
})
_XARGS_OPTIONAL = frozenset({"--eof", "--replace", "--max-lines"})
_XARGS_SWITCHES = frozenset({
    "--null", "--open-tty", "--interactive", "--no-run-if-empty", "--show-limits",
    "--verbose", "--exit", "--help", "--version",
})


@dataclass
class CommandState:
    shell: str
    ctx: ProtectedContext
    cwds: list[Path | None]
    env: dict[str, tuple[str, ...]]
    depth: int = 0
    budget: list[int] = field(default_factory=lambda: [0])
    chain_is_certain: bool = True
    exported: dict[str, bool] = field(default_factory=dict)
    prefix: tuple[str, ...] = ()
    called: bool = False


def clone_state(
    state: CommandState, shell: str | None = None, *, cwds: list[Path | None] | None = None
) -> CommandState:
    return replace(
        state, shell=state.shell if shell is None else shell,
        cwds=list(state.cwds if cwds is None else cwds), env=dict(state.env), depth=state.depth + 1,
        exported=dict(state.exported), prefix=(),
    )


def cmd_name(raw: str, *, powershell: bool) -> str:
    cleaned = raw.strip()
    sep = "\\" if powershell else "/"
    if sep in cleaned:
        cleaned = cleaned.rsplit(sep, 1)[-1]
    name = cleaned.lower() if powershell or os.name == "nt" else cleaned
    return name[:-4] if (os.name == "nt" and name.endswith(".exe")) else name


def xargs_command_index(words: list[str], idx: int) -> int | None:
    while idx < len(words):
        word = words[idx]
        if word == "--":
            return idx + 1
        if not word.startswith("-") or word == "-":
            return idx
        idx += 1
        if word.startswith("--"):
            flag, equals, _ = word.partition("=")
            if flag in _XARGS_REQUIRED:
                if not equals:
                    idx += 1
            elif flag not in _XARGS_OPTIONAL and (flag not in _XARGS_SWITCHES or equals):
                return None
            continue
        for pos, flag in enumerate(word[1:], start=1):
            if flag in "0oprtx":
                continue
            if flag in "eil":
                break
            if flag not in "adEIJLnPRSs":
                return None
            if pos == len(word) - 1:
                idx += 1
            break
    return idx if idx == len(words) else None


def check_across_cwds(
    target: str, state: CommandState, check_fn: Callable[[Path | None], GuardDecision | None],
    *, count_budget: bool = False,
) -> GuardDecision | None:
    multi_cwd, first_issue, any_safe = len(state.cwds) > 1, None, False
    for cwd in state.cwds:
        if count_budget:
            state.budget[0] += 1
            if state.budget[0] > MAX_TARGET_CHECKS:
                return unclear_decision("The command has too many targets to check safely.")
        issue = check_fn(cwd)
        if issue is None:
            any_safe = True
        elif first_issue is None:
            first_issue = issue
        if first_issue is not None and not multi_cwd:
            return first_issue
    if first_issue is not None:
        return unclear_folder_decision(target, shell=state.shell) if (multi_cwd and any_safe) else first_issue
    return None


def check_targets(
    raw_targets: Iterable[str], state: CommandState, *, is_destination: bool = False
) -> GuardDecision | None:
    for raw in raw_targets:
        issue = check_across_cwds(
            raw, state,
            lambda cwd, r=raw: evaluate_command_target(
                r, cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=is_destination
            ),
            count_budget=True,
        )
        if issue is not None:
            return issue
    return None


def _is_protected_holder(dst_path: Path, state: CommandState) -> bool:
    return any(same_path(dst_path, h) for h in (*state.ctx.protected_holders, *state.ctx.git_dirs))


def _check_move_glob_into_dir(
    src: str, src_name: str, src_parent: str, dst_path: Path, cwd: Path | None, state: CommandState
) -> GuardDecision | None:
    src_dir = normalize_shell_path(src_parent, shell=state.shell, cwd=cwd)
    entries = cached_dir_entries(src_dir, state.ctx) if src_dir is not None else None
    if entries is None:
        return None
    if len(entries) > targets_mod.MAX_WILDCARD_ENTRIES:
        return unclear_decision(f"The wildcard source `{src}` matched too many entries to check safely.")
    dst_is_holder = _is_protected_holder(dst_path, state)
    for name, is_dir, _ in entries:
        if not match_seg(name, src_name):
            continue
        if not dst_is_holder and not is_dir and name.casefold() != "sk8r.toml":
            continue
        if issue := evaluate_command_target(
            str(dst_path / name), cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=True
        ):
            return issue
    return None


def _check_move_dest_in_cwd(
    sources: list[str], destination: str, cwd: Path | None, state: CommandState
) -> GuardDecision | None:
    if issue := evaluate_command_target(
        destination, cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=True
    ):
        return issue
    dst_path = normalize_shell_path(destination, shell=state.shell, cwd=cwd)
    if dst_path is None or not (destination.endswith(("/", "\\")) or dst_path.is_dir()):
        return None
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
    return None


def check_move(
    sources: list[str], destination: str | None, state: CommandState
) -> GuardDecision | None:
    issue = check_targets(sources, state, is_destination=False)
    if issue is not None or destination is None:
        return issue
    if UNKNOWN in destination:
        return check_targets([destination], state, is_destination=True)
    return check_across_cwds(
        destination, state, lambda cwd: _check_move_dest_in_cwd(sources, destination, cwd, state)
    )


def extract_cd_target(args: list[str], *, shell: str, cmd_mode: bool = False) -> str | None:
    if cmd_mode:
        return next((a for a in args if not (a.startswith("/") and "/" not in a[1:])), None)
    if shell != "powershell":
        return next((a for a in args if a == "-" or STACK_ROTATE_RE.match(a) or not a.startswith("-")), None)
    for idx, arg in enumerate(args):
        if arg == ",":
            continue
        norm_arg = norm_ps_dash(arg)
        if norm_arg.startswith("-") and len(norm_arg) > 1:
            flag, has_colon, inline = norm_arg.partition(":")
            low = flag.lower()
            if low == "-lp" or "-path".startswith(low) or "-literalpath".startswith(low):
                return inline if has_colon else (args[idx + 1] if idx + 1 < len(args) else None)
        else:
            return arg
    return None


def apply_cd_target(
    target_raw: str | None, cwds: list[Path | None], *, shell: str, push: bool = False
) -> list[Path | None] | None:
    if target_raw is None:
        return [Path.home()] if (shell == "bash" and not push) else None
    if (push and STACK_ROTATE_RE.match(target_raw)) or UNKNOWN in target_raw:
        return [None]
    return list(dict.fromkeys(normalize_shell_path(target_raw, shell=shell, cwd=c) for c in cwds))


def check_bash_mv(args: list[str], state: CommandState) -> GuardDecision | None:
    target_dir: str | None = None
    no_target_dir, operands, idx, stop = False, [], 0, False
    while idx < len(args):
        arg = args[idx]
        if stop or not arg.startswith("-") or arg == "-":
            operands.append(arg)
        elif arg == "--":
            stop = True
        elif arg == "--target-directory":
            idx += 1
            target_dir = args[idx] if idx < len(args) else UNKNOWN
        elif arg.startswith("--target-directory="):
            target_dir = arg.split("=", 1)[1]
        elif arg == "--no-target-directory":
            no_target_dir = True
        elif arg == "--suffix":
            idx += 1
        elif not arg.startswith("--"):
            flags = arg[1:]
            no_target_dir |= "T" in flags
            if "t" in flags:
                rest = flags[flags.index("t") + 1 :]
                target_dir = rest if rest else (args[idx + 1] if idx + 1 < len(args) else UNKNOWN)
                idx += 0 if rest else 1
            elif flags.endswith("S"):
                idx += 1
        idx += 1
    if target_dir is not None:
        return check_move(operands, target_dir, state)
    if len(operands) < 2:
        return check_targets(operands, state)
    if no_target_dir:
        return check_targets(operands[:-1], state) or check_targets([operands[-1]], state, is_destination=True)
    return check_move(operands[:-1], operands[-1], state)
