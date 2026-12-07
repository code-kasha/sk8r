"""Optional advisory hooks. Installation always belongs to the user."""

import json
import shlex
import subprocess
import sys
import tomllib
from importlib.resources import files
from pathlib import Path

from sk8r.config import parse_config
from sk8r.git import GitError, find_root, run_git, run_git_bytes
from sk8r.instructions import check_single_name
from sk8r.pack import PackSkip, build, gather_facts, plan_pack
from sk8r.paths import resolve_inside
from sk8r.programs import tool
from sk8r.records import resolve_records_branch
from sk8r.safewrite import read_regular, replace_file
from sk8r.status import Snapshot, plan_facts


def template(name: str) -> str:
    """Read a shipped template."""
    return files("sk8r").joinpath("templates", name).read_text(encoding="utf-8-sig")


def hook_info() -> dict[str, str | int]:
    """Return the wrapper and manual installation guidance; install nothing."""
    return {
        "hook_version": 1,
        "wrapper": template("pre-commit.sh"),
        "instructions": "Ask your AI to propose the hook changes and review them before it writes. "
        "Inspect `git config --get core.hooksPath` and `git rev-parse --git-path hooks` first. "
        "Use the configured hooks directory (relative hooksPath is relative to the checkout). "
        "If pre-commit exists, preserve it and add the wrapper's if/else stanza before its final exit, "
        "without replacing its checks or exit policy. Otherwise save the wrapper as pre-commit there "
        "and run chmod +x on POSIX. Never overwrite an existing hook. Nothing is installed by sk8r.",
    }


def _refresh(project: Path) -> None:
    root = find_root(project)
    try:
        branch = run_git(["symbolic-ref", "--quiet", "--short", "HEAD"], root).strip()
    except GitError:
        branch = "HEAD"
    index_path = Path(run_git(["rev-parse", "--git-path", "index"], root).strip())
    if not index_path.is_absolute():
        index_path = root / index_path
    original = index_path.read_bytes()
    raw = run_git_bytes(["show", ":sk8r.toml"], root)
    config = parse_config(tomllib.loads(raw.decode("utf-8")), source=root / "sk8r.toml", root=root)
    if branch != resolve_records_branch(root, config.project):
        return
    if run_git_bytes(["ls-files", "--unmerged", "-z"], root):
        raise ValueError("conflicted index; refresh skipped")
    label = str(config.project.pack)
    resolve_inside(root, config.project.pack)
    target = root.joinpath(*config.project.pack.parts)
    old = run_git_bytes(["show", f":{label}"], root)
    old.decode("utf-8")
    if read_regular(target) != old:
        raise ValueError("pack has unstaged changes; refresh skipped")
    text = run_git_bytes(["show", f":{config.project.plan}"], root).decode("utf-8")
    data = plan_facts(text, config)
    data["source"] = {
        "branch": branch,
        "kind": "index",
        "label": f"working tree ({branch})",
        "plan": str(config.project.plan),
    }
    snapshot = Snapshot(root, config, data)
    new, _, size = build(old, gather_facts(snapshot), label)
    if size > config.pack.max_bytes:
        print("sk8r: warning: pack exceeds pack.max_bytes; trim handwritten text or plan", file=sys.stderr)
    if new == old:
        return
    # Git owns index locking, including GIT_INDEX_FILE during a real commit.
    # No filters or working-tree reads enter the blob being staged.
    blob = (
        subprocess.run(
            [tool("git"), "-c", "core.fsmonitor=false", "hash-object", "-w", "--stdin"],
            cwd=root,
            input=new,
            capture_output=True,
            check=True,
        )
        .stdout.decode("ascii")
        .strip()
    )
    entry = run_git_bytes(["ls-files", "--stage", "-z", "--", label], root).split(b"\0")[0]
    mode = entry.split(b" ")[0].decode("ascii")
    if mode not in ("100644", "100755"):
        raise ValueError("pack index entry is not a regular file")
    if (
        index_path.read_bytes() != original
        or run_git(["symbolic-ref", "--quiet", "--short", "HEAD"], root).strip() != branch
    ):
        raise ValueError("inputs changed concurrently; refresh skipped")
    resolve_inside(root, config.project.pack)
    check_single_name(target)
    replace_file(target, old, new)
    if index_path.read_bytes() != original or read_regular(target) != new:
        raise ValueError("inputs changed before staging; pack left unstaged")
    subprocess.run(
        [tool("git"), "-c", "core.fsmonitor=false", "update-index", "--cacheinfo", f"{mode},{blob},{label}"],
        cwd=root,
        capture_output=True,
        check=True,
    )


def refresh_hook(project: Path) -> None:
    """Refresh staged inputs without ever blocking a commit."""
    try:
        _refresh(project)
    except Exception as exc:  # noqa: BLE001 - advisory boundary must never block Git.
        print(f"sk8r: warning: pack hook skipped: {exc}", file=sys.stderr)


def remind_claude() -> None:
    """Emit context only for a supported successful commit and a stale pack."""
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict):
            return
        if event.get("hook_event_name") != "PostToolUse" or event.get("tool_name") != "Bash":
            return
        response = event.get("tool_response")
        if not isinstance(response, dict) or response.get("interrupted") or response.get("isError"):
            return
        if any(response.get(key, 0) != 0 for key in ("exit_code", "exitCode")):
            return
        tool_input = event.get("tool_input")
        if not isinstance(tool_input, dict) or not isinstance(tool_input.get("command"), str):
            return
        words = shlex.split(tool_input["command"])
        # Deliberately narrow heuristic: compound commands and alternate -C directories are unsupported.
        if len(words) < 2 or words[:2] != ["git", "commit"]:
            return
        if any(char in tool_input["command"] for char in ";&|`\n"):
            return
        cwd = event.get("cwd")
        if not isinstance(cwd, str):
            return
        plan = plan_pack(Path(cwd))
        if isinstance(plan, PackSkip) or not plan.changed:
            return
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PostToolUse",
                        "additionalContext": "The context pack is stale after a successful commit event. "
                        "Consider running `sk8r pack`, reviewing the refresh, then committing it. No refresh was performed.",
                    }
                }
            )
        )
    except Exception:  # noqa: BLE001 - malformed/unknown events must remain silent.
        return
