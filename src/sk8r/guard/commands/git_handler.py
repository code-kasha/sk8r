"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Pending review
Date: 2026-12-26
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from sk8r.guard.commands import context, git_exec, git_pathspec, handlers
from sk8r.guard.commands.decisions import unclear_decision
from sk8r.guard.commands.git_glob import PATTERN_CHARS
from sk8r.guard.commands.tokens import UNKNOWN
from sk8r.guard.models import GuardDecision

GIT_COMMANDS = frozenset({"git", "git.exe"})
_GLOBAL_ARG_FLAGS = frozenset({
    "--git-dir", "--work-tree", "--namespace",
    "--super-prefix", "--attr-source", "--config-env",
})
_RM_SHORT_FLAGS = frozenset("fnrq")
_MV_SHORT_FLAGS = frozenset("fknv")


@dataclass
class _GitGlobal:
    subcmd: str
    sub_args: list[str]
    cwds: list[Path | None]
    git_dir_raw: str | None = None
    work_tree_raw: str | None = None
    literal_pathspecs: bool = False
    glob_pathspecs: bool = False
    icase_pathspecs: bool = False
    unclear: bool = False


def _prefix_env_value(state: handlers.CommandState, key: str) -> str | None:
    target = key.lower() if state.shell == "powershell" else key
    for word in reversed(state.prefix):
        if match := handlers.ASSIGN_RE.match(word):
            name = match.group(1).lower() if state.shell == "powershell" else match.group(1)
            if name == target:
                return match.group(2)
    vals = state.env.get(target)
    return (vals[0] if len(vals) == 1 else UNKNOWN) if vals else None


def _sets_work_tree(setting: str | None) -> bool:
    return setting is not None and setting.partition("=")[0].strip().lower() == "core.worktree"


def _parse_git_global(args: list[str], state: handlers.CommandState | None) -> _GitGlobal | None:
    cwds: list[Path | None] = list(state.cwds) if state is not None else [None]
    git_dir_raw = _prefix_env_value(state, "GIT_DIR") if state is not None else None
    work_tree_raw = _prefix_env_value(state, "GIT_WORK_TREE") if state is not None else None
    literal = glob = icase = unclear = False
    idx = 0
    while idx < len(args):
        arg = args[idx]
        if not arg.startswith("-") or arg == "-":
            return _GitGlobal(
                arg.lower(), args[idx + 1 :], cwds, git_dir_raw, work_tree_raw, literal, glob, icase, unclear
            )
        if arg == "--":
            return None
        if arg in ("-C", "-c") or (len(arg) > 2 and arg[:2] in ("-C", "-c")):
            flag, val = arg[:2], (arg[2:] if len(arg) > 2 else (args[idx + 1] if idx + 1 < len(args) else None))
            idx += 0 if len(arg) > 2 else int(val is not None)
            unclear |= val is None
            if flag == "-C":
                if val is None or UNKNOWN in val:
                    cwds, unclear = list[Path | None]([None]), True
                elif val and state is not None:
                    nxt = handlers.apply_cd_target(val, cwds, shell=state.shell)
                    cwds = list[Path | None]([None]) if nxt is None or len(nxt) > handlers.MAX_CWDS else nxt
            else:
                unclear |= _sets_work_tree(val)
        elif arg.partition("=")[0] in _GLOBAL_ARG_FLAGS:
            flag, joined, val = arg.partition("=")
            idx += int(not joined)
            val = val if joined else (args[idx] if idx < len(args) else UNKNOWN)
            git_dir_raw = val if flag == "--git-dir" else git_dir_raw
            work_tree_raw = val if flag == "--work-tree" else work_tree_raw
            unclear |= flag == "--config-env" and _sets_work_tree(val)
        elif arg in ("--literal-pathspecs", "--noglob-pathspecs"):
            literal, glob = True, False
        elif arg == "--glob-pathspecs":
            glob, literal = True, False
        elif arg == "--icase-pathspecs":
            icase = True
        idx += 1
    return None


def _resolve_opt_paths(
    raw: str, cwds: list[Path | None], shell: str, flag: str
) -> tuple[list[Path | None], GuardDecision | None]:
    if not raw or UNKNOWN in raw:
        return [], unclear_decision(f"The `{flag}` path for `git` is not clear.")
    paths = handlers.apply_cd_target(raw, cwds, shell=shell)
    if paths is None or any(p is None for p in paths):
        return [], unclear_decision(f"The `{flag}` path for `git` is not clear.")
    return paths, None


def _resolve_git_states(
    parsed: _GitGlobal, state: handlers.CommandState
) -> tuple[list[tuple[handlers.CommandState, list[Path | None]]], GuardDecision | None]:
    if parsed.unclear:
        return [], unclear_decision("The options passed to `git` make the target repository unclear.")
    eff_cwds, wt_paths, extra_roots = list(parsed.cwds), None, []
    if parsed.work_tree_raw is not None:
        wt_paths, err = _resolve_opt_paths(parsed.work_tree_raw, eff_cwds, state.shell, "--work-tree")
        if err is not None:
            return [], err
        for path in wt_paths:
            assert path is not None
            extra_roots.append(path)
            if path not in eff_cwds:
                eff_cwds.append(path)
    if parsed.git_dir_raw is not None:
        gd_paths, err = _resolve_opt_paths(parsed.git_dir_raw, eff_cwds, state.shell, "--git-dir")
        if err is not None:
            return [], err
        for gd in gd_paths:
            assert gd is not None
            if any(context.same_path(gd, known) for known in state.ctx.git_dirs):
                continue
            if gd.name.casefold() == ".git":
                extra_roots.append(gd.parent)
                if wt_paths is None and gd.parent not in eff_cwds:
                    eff_cwds.append(gd.parent)
            elif wt_paths is None:
                return [], unclear_decision("The `--git-dir` target for `git` is not clear.")
    contexts = [state.ctx]
    for folder in (*eff_cwds, *extra_roots):
        if folder is None or (
            state.ctx.project_root is not None and context.is_ancestor(state.ctx.project_root, folder)
        ):
            continue
        other = context.build_protected_context(folder, is_guard_path=state.ctx.is_guard_path)
        if other.project_root is not None and not any(
            c.project_root is not None and context.same_path(c.project_root, other.project_root)
            for c in contexts
        ):
            contexts.append(other)
    return [
        (replace(state, ctx=ctx, cwds=eff_cwds), wt_paths or ([ctx.project_root] if ctx.project_root else [None]))
        for ctx in contexts
    ], None


def _parse_dry_run_args(
    args: list[str], short_flags: frozenset[str], *, allow_from_file: bool
) -> tuple[bool, bool, list[str]]:
    dry_run = from_file = stop = False
    operands, idx = [], 0
    while idx < len(args):
        arg = args[idx]
        if stop or (not arg.startswith("-") or arg == "-"):
            operands.append(arg)
        elif arg == "--":
            stop = True
        elif arg in ("-n", "--dry-run"):
            dry_run = True
        elif arg.startswith("--no-d"):
            dry_run = False
        elif allow_from_file and arg.startswith("--pathspec"):
            from_file = True
            idx += int("=" not in arg)
        elif not arg.startswith("--") and set(arg[1:]) <= short_flags and "n" in arg[1:]:
            dry_run = True
        idx += 1
    return dry_run, from_file, operands


def _check_git_rm(
    parsed: _GitGlobal, states: list[tuple[handlers.CommandState, list[Path | None]]]
) -> GuardDecision | None:
    dry_run, from_file, raw_specs = _parse_dry_run_args(parsed.sub_args, _RM_SHORT_FLAGS, allow_from_file=True)
    if dry_run:
        return None
    if from_file:
        return unclear_decision("The paths passed to `git rm --pathspec-from-file` are not clear.")
    has_exclude, positives = False, []
    for raw in raw_specs:
        if UNKNOWN in raw:
            return unclear_decision("The target for `git rm` is not clear.", raw)
        spec = git_pathspec.parse_git_pathspec(
            raw, literal=parsed.literal_pathspecs, glob=parsed.glob_pathspecs, icase=parsed.icase_pathspecs
        )
        if spec is None:
            return unclear_decision(f"The Git path pattern `{raw}` is not clear.", raw)
        if spec[2]:
            has_exclude = True
        else:
            positives.append((*spec, raw))
    if has_exclude and not positives:
        return unclear_decision("Exclude-only path patterns for `git rm` are not clear.")
    for pattern, is_top, _, is_icase, is_literal, is_glob, raw in positives:
        target = pattern or "."
        has_glob = not is_literal and any(ch in target for ch in PATTERN_CHARS)
        for st, top_cwds in states:
            cwds = top_cwds if is_top else st.cwds
            if is_top and any(c is None for c in cwds):
                return unclear_decision(f"The repository root for `{raw}` is not clear.", raw)
            if (issue := handlers.check_targets([target], replace(st, cwds=cwds))) is not None:
                return issue
            if has_glob or is_icase:
                for cwd in cwds:
                    issue = git_pathspec.check_git_pattern_in_cwd(
                        target, raw, cwd, st.ctx, shell=st.shell, is_glob=is_glob, is_icase=is_icase
                    )
                    if issue is not None:
                        return issue
    return None


def _check_git_mv(
    parsed: _GitGlobal, states: list[tuple[handlers.CommandState, list[Path | None]]]
) -> GuardDecision | None:
    dry_run, _, operands = _parse_dry_run_args(parsed.sub_args, _MV_SHORT_FLAGS, allow_from_file=False)
    if dry_run or not operands:
        return None
    for st, _ in states:
        issue = (
            handlers.check_targets(operands, st)
            if len(operands) < 2
            else handlers.check_move(operands[:-1], operands[-1], st)
        )
        if issue is not None:
            return issue
    return None


def _check_git_worktree(
    parsed: _GitGlobal, states: list[tuple[handlers.CommandState, list[Path | None]]]
) -> GuardDecision | None:
    args = parsed.sub_args
    idx = next((i for i, a in enumerate(args) if not a.startswith("-") or a == "--"), len(args))
    if idx >= len(args) or args[idx].lower() != "remove":
        return None
    operands, stop = [], False
    for arg in args[idx + 1 :]:
        if stop or not arg.startswith("-"):
            operands.append(arg)
        elif arg == "--":
            stop = True
    for st, _ in states:
        if (issue := handlers.check_targets(operands, st)) is not None:
            return issue
        for target in operands:
            if UNKNOWN in target:
                continue
            wts, too_many = git_pathspec.matching_worktrees(target, st.ctx)
            if too_many:
                return unclear_decision("Too many linked worktrees to check safely.", target)
            if wts and (issue := handlers.check_targets([str(p) for p in wts], st)) is not None:
                return issue
    return None


def is_risky_git(args: list[str]) -> bool:
    parsed = _parse_git_global(args, None)
    if parsed is None:
        return False
    if parsed.subcmd in ("rm", "mv"):
        return True
    if parsed.subcmd == "worktree":
        return any(a.lower() == "remove" for a in parsed.sub_args if not a.startswith("-"))
    scripts, _, unclear = git_exec.extract_git_exec_scripts(parsed.subcmd, parsed.sub_args)
    return bool(scripts) or unclear


def check_git(
    args: list[str],
    state: handlers.CommandState,
    *,
    eval_script_fn: Callable[[str, handlers.CommandState, bool], GuardDecision | None] | None = None,
) -> GuardDecision | None:
    parsed = _parse_git_global(args, state)
    if parsed is None or parsed.subcmd not in ("rm", "mv", "worktree", "submodule", "rebase"):
        return None
    if parsed.subcmd in ("submodule", "rebase"):
        scripts, _, unclear = git_exec.extract_git_exec_scripts(parsed.subcmd, parsed.sub_args)
        if not scripts and not unclear:
            return None
    states, err = _resolve_git_states(parsed, state)
    if err is not None:
        return err
    if parsed.subcmd in ("rm", "mv", "worktree"):
        return _check_git_rm(parsed, states) if parsed.subcmd == "rm" else (
            _check_git_mv(parsed, states) if parsed.subcmd == "mv" else _check_git_worktree(parsed, states)
        )
    return git_exec.check_git_exec(parsed.subcmd, parsed.sub_args, states, eval_script_fn)
