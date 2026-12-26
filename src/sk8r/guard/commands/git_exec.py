"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High)
Date: 2026-12-26
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from sk8r.guard.commands import child_env, handlers
from sk8r.guard.commands.decisions import unclear_decision
from sk8r.guard.commands.tokens import UNKNOWN
from sk8r.guard.models import GuardDecision

_UNKNOWN_NAME = "__sk8r_unknown__"
_REBASE_ARG_FLAGS = frozenset({
    "-s", "--strategy", "-X", "--strategy-option", "--onto", "--empty", "--whitespace",
})


def extract_git_exec_scripts(subcmd: str, args: list[str]) -> tuple[list[str], bool, bool]:
    if subcmd == "submodule":
        idx = 0
        while idx < len(args) and args[idx].startswith("-"):
            if args[idx] == "--":
                return [], False, False
            idx += 1
        if idx >= len(args) or args[idx].lower() != "foreach":
            return [], False, False
        idx += 1
        while idx < len(args):
            arg = args[idx]
            if arg == "--":
                idx += 1
                break
            if arg in ("-q", "--quiet", "--recursive"):
                idx += 1
            else:
                break
        script = " ".join(args[idx:]).strip()
        return ([script] if script else []), True, False
    if subcmd == "rebase":
        scripts: list[str] = []
        idx, unclear = 0, False
        while idx < len(args):
            arg = args[idx]
            if arg == "--":
                break
            if arg in _REBASE_ARG_FLAGS:
                idx += 2
                continue
            if arg.startswith("--ex") and "=" not in arg:
                if idx + 1 >= len(args):
                    unclear = True
                    break
                scripts.append(args[idx + 1])
                idx += 2
                continue
            if arg.startswith("--ex"):
                scripts.append(arg.split("=", 1)[1])
                idx += 1
                continue
            if arg.startswith("-") and not arg.startswith("--") and len(arg) > 1 and "x" in arg[1:]:
                pos = arg.index("x", 1)
                rest = arg[pos + 1 :]
                if rest:
                    scripts.append(rest)
                elif idx + 1 < len(args):
                    idx += 1
                    scripts.append(args[idx])
                else:
                    unclear = True
                    break
            idx += 1
        return scripts, False, unclear
    return [], False, False


def check_git_exec(
    subcmd: str,
    args: list[str],
    states: list[tuple[handlers.CommandState, list[Path | None]]],
    eval_script_fn: Callable[[str, handlers.CommandState, bool], GuardDecision | None] | None,
) -> GuardDecision | None:
    scripts, unknown_cwd, unclear = extract_git_exec_scripts(subcmd, args)
    if unclear:
        return unclear_decision("The command passed to `git rebase --exec` is not clear.")
    if not scripts:
        return None
    if eval_script_fn is None:
        return unclear_decision(f"The command passed to `git {subcmd}` is not clear.")
    for script in scripts:
        if not script.strip():
            continue
        for st, top_cwds in states:
            if st.depth >= 4:
                return unclear_decision("Nested shell command is too deep to verify.")
            cwds: list[Path | None] = [None] if unknown_cwd else list(top_cwds)
            sub = handlers.clone_state(st, "bash", cwds=cwds)
            sub.env = child_env.child_env(st, "bash")
            sub.exported = dict.fromkeys(sub.env, True)
            if (issue := eval_script_fn(script.replace(UNKNOWN, f"${_UNKNOWN_NAME}"), sub, False)) is not None:
                return issue
    return None
