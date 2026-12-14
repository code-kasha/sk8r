"""Optional hooks that can refuse commits only for a flatlined records Pulse."""

import json
import shlex
import subprocess
import sys
import tomllib
from dataclasses import dataclass, replace
from importlib.resources import files
from pathlib import Path, PurePosixPath
from typing import Any

from sk8r import pulse
from sk8r.config import Config, parse_config
from sk8r.git import GitError, find_root, run_git, run_git_bytes
from sk8r.instructions import check_single_name
from sk8r.journal import safe_directory
from sk8r.pack import PackSkip, build, gather_facts, plan_pack
from sk8r.paths import resolve_inside
from sk8r.patterns import matches_any
from sk8r.plan import join_plans, parse_plan
from sk8r.programs import tool
from sk8r.records import resolve_records_branch
from sk8r.safewrite import locked, read_regular, replace_file
from sk8r.status import Snapshot, facts_of, plan_facts

PULSE_REFUSED = 4  # consumed by templates/pre-commit.sh; other failures stay advisory
_REGULAR = (b"100644", b"100755")


class PulseRefusal(Exception):
    """The staged records fail Pulse check B or C."""


class PolicyRefusal(PulseRefusal):
    """An AI session is committing while the agreement differs from the approved one."""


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
        "preserving its checks and adding only the Pulse refusal. Otherwise save the wrapper as pre-commit there "
        "and run chmod +x on POSIX. Never overwrite an existing hook. Nothing is installed by sk8r.",
    }


def _source(branch: str, config: Config) -> dict[str, str]:
    return {
        "branch": branch,
        "kind": "index",
        "label": f"working tree ({branch})",
        "plan": str(config.project.plan),
    }


@dataclass(frozen=True)
class _Index:
    root: Path
    branch: str
    path: Path
    original: bytes

    def verify(self) -> None:
        if (
            self.path.read_bytes() != self.original
            or run_git(["symbolic-ref", "--quiet", "--short", "HEAD"], self.root).strip() != self.branch
        ):
            raise ValueError("inputs changed concurrently; refresh skipped")

    def entries(self, labels: list[str]) -> dict[str, bytes]:
        raw = run_git_bytes(["--literal-pathspecs", "ls-files", "--stage", "-z", "--", *labels], self.root)
        entries = {}
        for entry in raw.split(b"\0"):
            if entry:
                metadata, label = entry.split(b"\t", 1)
                entries[label.decode("utf-8")] = metadata.split(b" ", 1)[0]
        return entries


def _checked_out(staged: bytes, working: bytes | None) -> tuple[bytes | None, bool]:
    """The working bytes and whether they are the staged blob checked out with CRLF line endings.

    ``core.autocrlf=true`` (common on Windows) stores LF and checks out CRLF, so an unchanged file differs from its
    blob byte for byte. Anything else that differs is a real unstaged change, reported as ``(None, False)``.
    """
    if working is None:
        return None, False
    if working == staged:
        return working, False
    if b"\r" not in staged and working == staged.replace(b"\n", b"\r\n"):
        return working, True
    return None, False


def _stage(
    index: _Index, path: PurePosixPath, new: bytes, working_old: bytes, working_new: bytes, *, is_pulse: bool = False
) -> None:
    root, label = index.root, str(path)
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
    mode = index.entries([label]).get(label)
    if mode is None or mode not in _REGULAR:
        raise ValueError(f"{label} index entry is not a regular file")
    index.verify()
    resolve_inside(root, path)
    target = root.joinpath(*path.parts)
    check_single_name(target)
    if is_pulse:
        if target.parent != root:
            safe_directory(root, target.parent)
        pulse.write_plan(root, target, working_old, working_new, "sk8r pack --hook")
    else:
        replace_file(target, working_old, working_new)
    if index.path.read_bytes() != index.original or read_regular(target) != working_new:
        raise ValueError(f"inputs changed before staging; {label} left unstaged")
    subprocess.run(
        [tool("git"), "-c", "core.fsmonitor=false", "update-index", "--cacheinfo", f"{mode.decode()},{blob},{label}"],
        cwd=root,
        capture_output=True,
        check=True,
    )


def _records_changed(index: _Index, config: Config, staged_settings: dict[str, Any]) -> bool:
    raw = run_git_bytes(["diff", "--cached", "--no-renames", "--name-only", "-z", "--"], index.root)
    changed = raw.decode("utf-8", errors="surrogateescape").split("\0")
    if any(matches_any(config.records(), path) for path in changed if path):
        return True
    if "sk8r.toml" not in changed:
        return False
    try:
        previous = run_git_bytes(["show", "HEAD:sk8r.toml"], index.root)
    except GitError:
        return True  # the first commit of the opt-in configuration
    prior = tomllib.loads(previous.decode("utf-8"))
    return any(prior.get(key) != staged_settings.get(key) for key in ("agents", "teammates", "plan")) or any(
        prior.get("project", {}).get(key) != staged_settings.get("project", {}).get(key)
        for key in ("plan", "pack", "pack_rules", "log", "records_branch")
    )


def _staged_pulse(index: _Index, config: Config) -> Snapshot:
    labels = [str(path) for path in config.project.plans]
    entries = index.entries(labels)
    parts = []
    for label in labels:
        mode = entries.get(label)
        if mode is None and label == labels[0]:
            text = ""  # deleting the root plan removes the Pulse and its Next line
        elif mode not in _REGULAR:
            raise ValueError(f"staged plan {label} is missing or is not a regular file")
        else:
            text = run_git_bytes(["show", f":{label}"], index.root).decode("utf-8")
        parts.append((label, text))
    plan = join_plans([(label, parse_plan(text, config)) for label, text in parts])
    data = facts_of(plan, config)
    data["source"] = _source(index.branch, config)
    data["task_list"] = {"available": labels[0] in entries}
    return Snapshot(index.root, config, data, parts[0][1], plan)


def _check_pulse(index: _Index, snapshot: Snapshot, staged_settings: dict[str, Any]) -> _Index | None:
    root, config = snapshot.root, snapshot.config
    title, path = config.pulse, config.project.plan
    assert title
    current = pulse.judge(root, config, snapshot.joined(), snapshot.plan_text, index.branch)
    assert current is not None
    if current.state == "flatlined":
        if _records_changed(index, config, staged_settings):
            index.verify()
            reason = current.reasons[0]
            message = reason.message[:1].upper() + reason.message[1:]
            repair = reason.repair
            if current.section and current.section.edited:
                repair = f"Review and correct the hand edit in {path}, then run sk8r pulse adopt"
            if not snapshot.data["task_list"]["available"]:
                repair = f'Restore {path}, then run sk8r pulse next "<text>"'
            raise PulseRefusal(f"Commit refused. {message}. {repair}, stage {path}, and retry.")
        # Refreshing the pack here would add a record to an otherwise unrelated commit.
        return None
    if current.state == "skipped" and current.section and not current.section.edited:
        with locked(root, wait=0):
            working = read_regular(root.joinpath(*path.parts))
            if working is None or working.replace(b"\r\n", b"\n") != snapshot.plan_text.encode().replace(
                b"\r\n", b"\n"
            ):
                print(f"sk8r: warning: {path} has unstaged changes; Pulse refresh skipped", file=sys.stderr)
            else:
                new = pulse.revived_snapshot(snapshot, current)
                refreshed = pulse.read_section(new, title)
                assert refreshed is not None
                working_new = pulse.revived(working.decode(), title, refreshed.in_progress)
                _stage(index, path, new.encode(), working, working_new.encode(), is_pulse=True)
                return replace(index, original=index.path.read_bytes())
    elif current.section and current.section.edited:
        print(f"sk8r: warning: {path} has a hand-edited Pulse; review it and run sk8r pulse adopt", file=sys.stderr)
    return index


def _check_policy(root: Path) -> None:
    """Compare the staged and checked-out policy files with the copy the owner approved, if there is one.

    This catches what the guard's tool hook can't see. A person is only told: committing is theirs to decide.
    """
    from sk8r import guard

    checker = guard.Guard()
    project = checker.project(root)
    entry = checker.store.get(guard.key(project.main)) if project else None
    if project is None or entry is None:
        return
    problems, config = checker.policy(project)
    if config is not None and config.agents is not None and config.agents.guard == "off":
        return
    changed = [problem.file for problem in problems]
    for file, approved in entry["files"].items():
        try:
            staged = guard.normal_text(run_git_bytes(["show", f":{file}"], root))
        except (GitError, UnicodeDecodeError):
            staged = None
        # A policy file may be left out of Git, so one that isn't staged counts only when HEAD has it.
        if staged is None and not run_git_bytes(["ls-tree", "--name-only", "HEAD", "--", file], root):
            continue
        if staged != approved:
            changed.append(file)
    if not changed:
        return
    names = ", ".join(dict.fromkeys(changed))
    folder = project.main
    advice = f"Owner: `sk8r guard restore --project {folder}`, or `sk8r guard approve --project {folder}`"
    if guard.in_agent_session():
        raise PolicyRefusal(f"Commit refused. {names} differs from the version the owner approved. {advice}.")
    print(f"sk8r: warning: {names} differs from the approved version. {advice}.", file=sys.stderr)


def _refresh(project: Path) -> None:
    root = find_root(project)
    _check_policy(root)
    try:
        branch = run_git(["symbolic-ref", "--quiet", "--short", "HEAD"], root).strip()
    except GitError:
        branch = "HEAD"
    path = root / run_git(["rev-parse", "--git-path", "index"], root).strip()
    index = _Index(root, branch, path, path.read_bytes())
    raw = run_git_bytes(["show", ":sk8r.toml"], root)
    settings = tomllib.loads(raw.decode("utf-8"))
    config = parse_config(settings, source=root / "sk8r.toml", root=root)
    if branch != resolve_records_branch(root, config.project):
        return
    if run_git_bytes(["ls-files", "--unmerged", "-z"], root):
        raise ValueError("conflicted index; refresh skipped")
    snapshot = None
    if config.pulse:
        snapshot = _staged_pulse(index, config)
        after_pulse = _check_pulse(index, snapshot, settings)
        if after_pulse is None:
            return
        if after_pulse is not index:
            # Re-read the staged bytes and plan references after revival.
            index = after_pulse
            if run_git_bytes(["show", ":sk8r.toml"], root) != raw:
                raise ValueError("staged settings changed concurrently; refresh skipped")
            snapshot = _staged_pulse(index, config)
    label = str(config.project.pack)
    resolve_inside(root, config.project.pack)
    target = root.joinpath(*config.project.pack.parts)
    old = run_git_bytes(["show", f":{label}"], root)
    old.decode("utf-8")
    working = read_regular(target)
    working_old, crlf = _checked_out(old, working)
    if working_old is None:
        raise ValueError("pack has unstaged changes; refresh skipped")
    if snapshot is None:
        text = run_git_bytes(["show", f":{config.project.plan}"], root).decode("utf-8")
        data = plan_facts(text, config)
        data["source"] = _source(branch, config)
        snapshot = Snapshot(root, config, data)
    new, _, size = build(old, gather_facts(snapshot), label)
    if size > config.pack.max_bytes:
        print("sk8r: warning: pack exceeds pack.max_bytes; trim handwritten text or plan", file=sys.stderr)
    if new != old:
        _stage(index, config.project.pack, new, working_old, new.replace(b"\n", b"\r\n") if crlf else new)


def refresh_hook(project: Path) -> int:
    """Refresh staged inputs, refusing only a confirmed Pulse violation in staged records."""
    try:
        _refresh(project)
    except PulseRefusal as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return PULSE_REFUSED
    except Exception as exc:  # noqa: BLE001 - operational failures stay advisory.
        print(f"sk8r: warning: pack hook skipped: {exc}", file=sys.stderr)
    return 0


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
