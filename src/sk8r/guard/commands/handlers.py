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

from sk8r.guard.commands.context import ProtectedContext, _is_ancestor, _same_path, normalize_shell_path
from sk8r.guard.commands.targets import MAX_WILDCARD_ENTRIES, evaluate_command_target
from sk8r.guard.commands.tokens import UNKNOWN, tokenize
from sk8r.guard.models import GuardDecision

_GLOB_CHARS = frozenset("*?[")
_GIT_NAMES = frozenset({".git", "objects", "refs", "head", "packed-refs", "commondir"})

ASSIGN_RE = re.compile(r"^([A-Za-z_]\w*)=(.*)$")
MAX_TARGET_CHECKS = 200
MAX_CWDS = 8
MAX_DIR_STACK = 32
BASH_DELETE = frozenset({"rm", "rmdir", "unlink", "shred"})
BASH_MOVE = frozenset({"mv"})
CMD_DELETE = frozenset({"del", "erase", "rd", "rmdir"})
CMD_MOVE = frozenset({"move", "ren", "rename"})
SHELLS = frozenset({"bash", "sh", "dash", "zsh", "pwsh", "powershell", "cmd", "cmd.exe"})
_WRAPPER_ARG_FLAGS = {
    "sudo": frozenset({"-u", "-g", "-C", "-h", "-p", "-r", "-t"}),
    "env": frozenset({"-u", "-C"}),
    "nice": frozenset({"-n"}),
    "ionice": frozenset({"-c", "-n", "-p", "-P", "-u"}),
    "stdbuf": frozenset({"-i", "-o", "-e"}),
}


@dataclass
class CommandState:
    shell: str
    ctx: ProtectedContext
    cwds: list[Path | None]
    env: dict[str, tuple[str, ...]]
    old_cwds: list[Path | None] = field(default_factory=lambda: [None])
    dir_stack: list[list[Path | None]] = field(default_factory=list)
    depth: int = 0
    budget: list[int] = field(default_factory=lambda: [0])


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


def check_targets(
    raw_targets: Iterable[str],
    state: CommandState,
    *,
    is_destination: bool = False,
) -> GuardDecision | None:
    for raw in raw_targets:
        for cwd in state.cwds:
            state.budget[0] += 1
            if state.budget[0] > MAX_TARGET_CHECKS:
                return unclear_decision("The command has too many targets to check safely.")
            issue = evaluate_command_target(
                raw, cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=is_destination
            )
            if issue is not None:
                return issue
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
            issue = evaluate_command_target(
                destination, cwd=cwd, shell=state.shell, ctx=state.ctx, is_destination=True
            )
            if issue is not None:
                return issue
            for src in sources:
                if UNKNOWN in src:
                    continue
                src_name = re.split(r"[\\/]", src.rstrip("/\\"))[-1]
                if not src_name:
                    continue
                if any(ch in src_name for ch in _GLOB_CHARS):
                    src_parent = src[: max(src.rfind("/"), src.rfind("\\")) + 1] or "."
                    src_dir = normalize_shell_path(src_parent, shell=state.shell, cwd=cwd)
                    if src_dir is not None and src_dir.is_dir():
                        try:
                            for count, entry in enumerate(src_dir.iterdir()):
                                if count >= MAX_WILDCARD_ENTRIES:
                                    break
                                match_name = entry.name.casefold() if os.name == "nt" else entry.name
                                pat = src_name.casefold() if os.name == "nt" else src_name
                                if fnmatch.fnmatchcase(match_name, pat):
                                    issue = evaluate_command_target(
                                        str(dst_path / entry.name),
                                        cwd=cwd,
                                        shell=state.shell,
                                        ctx=state.ctx,
                                        is_destination=True,
                                    )
                                    if issue is not None:
                                        return issue
                        except OSError:
                            pass
                else:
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
        elif not stop_flags and arg in ("--suffix", "--backup"):
            idx += 1
        elif not stop_flags and arg.startswith("-") and not arg.startswith("--") and len(arg) > 1:
            flags = arg[1:]
            if "T" in flags:
                no_target_dir = True
            if "t" in flags:
                rest = flags[flags.index("t") + 1 :]
                if rest:
                    target_dir = rest
                else:
                    idx += 1
                    target_dir = args[idx] if idx < len(args) else UNKNOWN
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


def _name_pattern_is_safe(
    pattern: str,
    *,
    case_insensitive: bool,
    starts: list[str],
    state: CommandState,
) -> bool:
    if not pattern or UNKNOWN in pattern or "/" in pattern or "\\" in pattern or pattern in (".", ".."):
        return False
    fold = case_insensitive or os.name == "nt"
    pat = pattern.casefold() if fold else pattern
    protected: set[str] = set(_GIT_NAMES) | {"sk8r.toml"}
    if state.ctx.project_root is not None:
        protected.add(state.ctx.project_root.name)
    for item in (*state.ctx.protected_files, *state.ctx.protected_holders):
        if item.name:
            protected.add(item.name)
    for start in starts:
        for cwd in state.cwds:
            base = normalize_shell_path(start, shell=state.shell, cwd=cwd)
            if base is None or not base.is_dir():
                continue
            try:
                for count, child in enumerate(base.iterdir()):
                    if count >= MAX_WILDCARD_ENTRIES:
                        break
                    if child.is_dir() and os.path.lexists(child / "sk8r.toml"):
                        protected.add(child.name)
            except OSError:
                pass
    return not any(fnmatch.fnmatchcase(name.casefold() if fold else name, pat) for name in protected)


def _find_start_in_git(starts: list[str], state: CommandState) -> bool:
    for start in starts:
        for cwd in state.cwds:
            base = normalize_shell_path(start, shell=state.shell, cwd=cwd)
            if base is None:
                return True
            if any(_same_path(base, gd) or _is_ancestor(gd, base) for gd in state.ctx.git_dirs):
                return True
    return False


def check_find(args: list[str], state: CommandState) -> GuardDecision | None:
    starts: list[str] = []
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok in ("-H", "-L", "-P") or (tok.startswith("-O") and len(tok) == 3 and tok[2].isdigit()):
            idx += 1
        elif tok == "-D":
            idx += 2
        else:
            break
    while idx < len(args) and not args[idx].startswith(("-", "(", "!")):
        starts.append(args[idx])
        idx += 1
    if not starts:
        starts = ["."]
    destructive, has_or_or_not = False, False
    name_filters: list[tuple[str, bool]] = []
    exec_extras: list[str] = []
    while idx < len(args):
        token = args[idx]
        if token in ("-o", "-or", "!", "-not"):
            has_or_or_not = True
        elif token in ("-name", "-iname") and idx + 1 < len(args):
            name_filters.append((args[idx + 1], token == "-iname"))
            idx += 1
        elif token == "-delete":
            destructive = True
        elif token in ("-exec", "-execdir", "-ok", "-okdir") and idx + 1 < len(args):
            inner = cmd_name(args[idx + 1], powershell=False)
            end = idx + 2
            while end < len(args) and args[end] not in (";", "+"):
                end += 1
            if inner in BASH_DELETE or inner in BASH_MOVE:
                destructive = True
                for operand in args[idx + 2 : end]:
                    if operand != "{}" and not operand.startswith("-"):
                        exec_extras.append(operand)
            idx = end
        idx += 1
    if not destructive:
        return None
    if exec_extras:
        if (extra_issue := check_targets(exec_extras, state)) is not None:
            return extra_issue
    if (
        name_filters
        and not has_or_or_not
        and not _find_start_in_git(starts, state)
        and any(_name_pattern_is_safe(p, case_insensitive=ci, starts=starts, state=state) for p, ci in name_filters)
    ):
        return None
    return check_targets(starts, state)


def unwrap_command(words: list[str], state: CommandState) -> tuple[list[str], GuardDecision | None]:
    idx = 0
    while idx < len(words):
        word = words[idx]
        if state.shell == "bash" and ASSIGN_RE.match(word):
            idx += 1
            continue
        if state.shell == "powershell" and word in ("&", "."):
            idx += 1
            continue
        low = cmd_name(word, powershell=state.shell == "powershell")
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
                if low == "env" and (cur == "-S" or cur.startswith("--split-string=")):
                    raw_split = cur.split("=", 1)[1] if "=" in cur else (words[idx + 1] if idx + 1 < len(words) else "")
                    if UNKNOWN in raw_split:
                        return [], unclear_decision("The command passed to `env -S` contains an unknown value.")
                    split_words = [t.text for t in tokenize(raw_split, powershell=False) if not t.operator]
                    rest = words[idx + (1 if "=" in cur else 2) :]
                    return unwrap_command(split_words + rest, state)
                if cur in arg_flags:
                    idx += 2
                elif cur.startswith("-") or (low == "env" and ASSIGN_RE.match(cur)):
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
            inner_words, inner_issue = unwrap_command(words[idx:], state)
            if inner_issue is not None:
                return [], inner_issue
            if inner_words:
                inner = cmd_name(inner_words[0], powershell=False)
                if inner in BASH_DELETE or inner in BASH_MOVE or inner in SHELLS or inner in ("eval", "find"):
                    return [], unclear_decision(f"Targets passed through `xargs {inner}` are not clear.")
            return [], None
        break
    return words[idx:], None
