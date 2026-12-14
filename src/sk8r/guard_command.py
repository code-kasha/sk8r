"""The ``sk8r guard`` command: the owner's approvals, the hook in each tool's user settings, and a check for any agent."""

from __future__ import annotations

import difflib
import json
import sys
from argparse import Namespace
from pathlib import Path, PurePosixPath
from typing import Any

from sk8r import context_cache
from sk8r.config import CONFIG_FILE, Config, ConfigError, load_config
from sk8r.context import Record
from sk8r.context_install import SettingsError, managed_groups, read_settings
from sk8r.git import find_root
from sk8r.guard import (
    GUARD_VERSION,
    Guard,
    GuardError,
    Write,
    in_agent_session,
    key,
    main_checkout,
    normal_text,
    now,
    policy_files,
    read_store,
    store_path,
    write_store,
)
from sk8r.guard_hook import HOOK_COMMAND
from sk8r.instructions import check_single_name, line_end
from sk8r.safewrite import SafeWriteError, read_regular, replace_file

HOOK_TIMEOUT_SECONDS = 30
_MATCHERS = {
    "claude": {
        "PreToolUse": "Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell|Monitor",
        "PostToolUse": "Bash|PowerShell|Monitor",
    },
    "codex": {"PreToolUse": "^(Bash|apply_patch)$", "PostToolUse": "^Bash$"},
}

Texts = dict[str, str | None]


def _root(args: Namespace) -> Path:
    return main_checkout(find_root(args.project or Path.cwd()).resolve())


def _owner(action: str, word: str) -> bool:
    """Ask the person at the terminal to type ``word``; an AI session or a pipe can't confirm."""
    if in_agent_session() or not sys.stdin.isatty():
        print(
            f"sk8r: only the owner can {action}. Run this command yourself in a terminal, outside an AI chat.",
            file=sys.stderr,
        )
        return False
    try:
        return input(f"To {action}, type {word}: ").strip() == word
    except EOFError:
        return False


def _path(root: Path, file: str) -> Path:
    return root.joinpath(*PurePosixPath(file).parts)


def _read(root: Path, files: tuple[str, ...]) -> Texts:
    texts: Texts = {}
    for file in files:
        raw = read_regular(_path(root, file))
        texts[file] = None if raw is None else normal_text(raw)
    return texts


def _changes(old: Texts, new: Texts) -> list[str]:
    lines: list[str] = []
    for file in dict.fromkeys((*old, *new)):
        before, after = old.get(file), new.get(file)
        if before != after:
            lines += difflib.unified_diff(
                (before or "").splitlines(),
                (after or "").splitlines(),
                f"approved/{file}" if before is not None else f"approved/{file} (absent)",
                f"now/{file}" if after is not None else f"now/{file} (missing)",
                lineterm="",
            )
    return lines


def _team(config: Config) -> list[str]:
    lines = []
    for name, mate in config.teammates.items():
        if mate.active:
            identifier = mate.identifier(name)
            lead = config.agents is not None and identifier == config.agents.lead
            rights = "lead" if lead else f"may create {', '.join(mate.may_create) or 'nothing'}"
            lines.append(f"  {identifier}: {rights}")
    return lines


def approve(args: Namespace) -> int:
    """Store the project's current policy files as the approved ones."""
    root = _root(args)
    config = load_config(root)
    if config.agents is None or config.agents.lead is None:
        raise GuardError(f"{CONFIG_FILE} names no lead. Set up the team first with `sk8r team init`.")
    files = _read(root, policy_files(config))
    if files[str(config.agents.agreement)] is None:
        raise GuardError(f"{config.agents.agreement} is missing. Run `sk8r team init` first.")
    old, store = read_store()
    entry = store["projects"].get(key(root))
    previous = entry["files"] if entry else None
    name = config.project.name
    if previous == files:
        print(f"{name}: this agreement is already approved.")
        return 0
    print(f"{name} ({root})")
    if previous is None:
        print("The guard will hold AI writers to these files as they are now:")
        for file, text in files.items():
            print(f"  {file}" + ("" if text is not None else " (absent, and must stay so)"))
    else:
        print("Changes since you approved it:")
        print("\n".join(_changes(previous, files)))
    print("Who may write:")
    print("\n".join(_team(config)))
    if config.agents.guard == "off":
        print('This turns the guard off for this project ([agents] guard = "off").')
    if not _owner("approve this agreement", name):
        print("sk8r: not approved; nothing changed.", file=sys.stderr)
        return 1
    if _read(root, policy_files(config)) != files:
        raise GuardError("The files changed while you were reviewing them. Run the command again.")
    store["projects"][key(root)] = {"root": str(root), "project": name, "approved": now(), "files": files}
    write_store(old, store)
    print(f"Approved. The copy is in {store_path()}.")
    return 0


def restore(args: Namespace) -> int:
    """Put the approved policy files back, keeping the changed ones as evidence outside the repository."""
    root = _root(args)
    _, store = read_store()
    entry = store["projects"].get(key(root))
    if entry is None:
        raise GuardError(f"No approved agreement for {root}. Run `sk8r guard approve` after reviewing it.")
    raws = {file: read_regular(_path(root, file)) for file in entry["files"]}
    current: Texts = {
        file: None if raw is None else raw.decode("utf-8", errors="replace").replace("\r\n", "\n")
        for file, raw in raws.items()
    }
    changed = [file for file, text in entry["files"].items() if current[file] != text]
    if not changed:
        print(f"{entry['project']}: the agreement matches the approved version.")
        return 0
    print(f"{entry['project']} ({root})\nChanges that will be undone:")
    print("\n".join(_changes({f: entry["files"][f] for f in changed}, {f: current[f] for f in changed})))
    evidence = context_cache.state_directory() / "guard-evidence" / f"{root.name}-{now().replace(':', '')}"
    print(f"The changed files will be kept in {evidence}.")
    if not _owner("restore the approved version", str(entry["project"])):
        print("sk8r: nothing changed.", file=sys.stderr)
        return 1
    for file in changed:
        raw, approved = raws[file], entry["files"][file]
        target = _path(root, file)
        if raw is not None:
            copy = _path(evidence, file)
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(raw)
        if approved is None:
            if read_regular(target) != raw:
                raise GuardError(f"{file} changed while sk8r was working. Run the command again.")
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            replace_file(target, raw, approved.encode("utf-8").replace(b"\n", line_end(raw or b"")))
        print(f"Restored {file}.")
    print("If the change was staged or committed, check `git status` and commit the restored files.")
    return 0


def forget(args: Namespace) -> int:
    """Remove the approved copy, for a project that was moved or is finished."""
    root = (args.project or Path.cwd()).resolve()
    if root.is_dir():
        root = _root(args)
    old, store = read_store()
    entry = store["projects"].get(key(root))
    if entry is None:
        print(f"No approved agreement for {root}.")
        return 0
    if not _owner("remove this approval", str(entry["project"])):
        print("sk8r: nothing changed.", file=sys.stderr)
        return 1
    del store["projects"][key(root)]
    write_store(old, store)
    print(f"Removed the approval for {entry['project']}.")
    return 0


def status(args: Namespace) -> int:
    """Say whether the project's agreement is the approved one, and where the hook is installed."""
    root = find_root(args.project or Path.cwd()).resolve()
    guard = Guard()
    project = guard.project(root)
    hooks = {tool: _installed(tool) for tool in _MATCHERS}
    data: dict[str, Any] = {"guard_version": GUARD_VERSION, "root": str(root), "hooks": hooks, "problems": []}
    if project is None:
        data["state"] = "not-governed"
        lines = [f"{root.name}: no team in {CONFIG_FILE}, so the guard leaves this folder alone."]
    else:
        problems, config = guard.policy(project)
        off = config is not None and config.agents is not None and config.agents.guard == "off"
        data["state"] = "off" if off else problems[0].code if problems else "approved"
        data["problems"] = [{"code": p.code, "file": p.file, "message": p.message} for p in problems]
        if off:
            lines = [f"{project.name}: the guard is off, approved by the owner."]
        elif config is not None:
            lines = [f"{project.name}: the agreement is the approved one. Who may write:", *_team(config)]
        else:
            lines = [f"{project.name}: the guard blocks AI writes here."]
            lines += [f"  {p.code}: {p.message}" for p in problems]
    lines += [f"{tool}: the hook is {'installed' if found else 'not installed'}." for tool, found in hooks.items()]
    print(json.dumps(data, ensure_ascii=False) if args.json else "\n".join(lines))
    return 0 if data["state"] in ("approved", "off", "not-governed") else 1


def check(args: Namespace) -> int:
    """Check one agent's access, for tools whose writes the hook can't stop."""
    writes = [Write(path.absolute()) for path in args.paths]
    if not writes:
        writes = [Write(find_root(args.project or Path.cwd()).resolve(), "enter")]
    verdict = Guard().check(args.agent, writes)
    if args.json:
        print(json.dumps(verdict.data(), ensure_ascii=False))
    elif verdict.allowed:
        print(f"{args.agent} may {'change these files' if args.paths else 'work here'}.")
    else:
        print(f"sk8r: blocked [{verdict.code}]: {verdict.message}", file=sys.stderr)
    return 0 if verdict.allowed else 1


def settings_path(tool: str) -> Path:
    """The tool's user settings file that holds its hooks."""
    if tool == "claude":
        return context_cache.home("CLAUDE_CONFIG_DIR", Path.home() / ".claude") / "settings.json"
    return context_cache.home("CODEX_HOME", Path.home() / ".codex") / "hooks.json"


def hook_groups(tool: str) -> dict[str, Record]:
    """The matcher group sk8r adds for each event."""
    groups = {}
    for event, matcher in _MATCHERS[tool].items():
        handler: Record = {"type": "command", "timeout": HOOK_TIMEOUT_SECONDS}
        if tool == "claude":
            handler.update(command=HOOK_COMMAND, args=[tool])
            if event == "PreToolUse":
                handler["onFailure"] = "block"
        else:
            handler["command"] = f"{HOOK_COMMAND} {tool}"
        groups[event] = {"matcher": matcher, "hooks": [handler]}
    return groups


def _installed(tool: str) -> bool:
    try:
        hooks = read_settings(read_regular(settings_path(tool))).get("hooks", {})
        return all(group in hooks.get(event, []) for event, group in hook_groups(tool).items())
    except (OSError, ValueError, AttributeError, TypeError, SafeWriteError):
        return False


def edit_hook(args: Namespace) -> int:
    """Add the hook to a tool's user settings, or take it out."""
    tool, install = args.tool, args.guard_action == "install"
    target = settings_path(tool)
    if target.parent.is_dir():
        check_single_name(target)
    old = read_regular(target)
    data = read_settings(old)
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise SettingsError(f"The hooks in {target} must be a JSON object.")
    expected = hook_groups(tool)
    owned = managed_groups(hooks, HOOK_COMMAND)
    for event, group in owned:
        if install and group != expected.get(event):
            raise SettingsError(f"{target} has a changed sk8r-guard hook. Run `sk8r guard uninstall {tool}` first.")
    present = {event for event, _ in owned}
    if (install and present == expected.keys()) or (not install and not owned):
        print(f"sk8r-guard is already {'installed in' if install else 'absent from'} {target}.")
        return 0
    if install:
        for event, group in expected.items():
            if event not in present:
                hooks.setdefault(event, []).append(group)
    else:
        for event, group in owned:
            hooks[event].remove(group)
            if not hooks[event]:
                del hooks[event]
    if not hooks:
        del data["hooks"]
    print(f"{'Add sk8r-guard to' if install else 'Remove sk8r-guard from'} {target}:")
    print(json.dumps(expected if install else [group for _, group in owned], indent=2))
    if install:
        print(
            "It checks AI writes in every project that has a team. AI writes in a project are blocked until its owner "
            "runs `sk8r guard approve` there."
        )
        if args.dry_run:
            return 0
        if not args.yes and not _confirmed():
            print("sk8r: confirmation required; review the preview and use --yes.", file=sys.stderr)
            return 1
    elif not _owner("remove the guard", tool):
        print("sk8r: nothing changed.", file=sys.stderr)
        return 1
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    replace_file(target, old, text.encode("utf-8").replace(b"\n", line_end(old or b"")))
    print(f"Updated {target}.")
    if install and tool == "codex":
        print(
            f"Codex runs a new hook only once you trust it: open Codex, run /hooks, review {HOOK_COMMAND} and trust it."
        )
    return 0


def _confirmed() -> bool:
    try:
        return sys.stdin.isatty() and input("Apply this change? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def command(args: Namespace) -> int:
    """Run one ``sk8r guard`` action."""
    actions = {
        "approve": approve,
        "restore": restore,
        "forget": forget,
        "status": status,
        "check": check,
        "install": edit_hook,
        "uninstall": edit_hook,
    }
    try:
        return actions[args.guard_action](args)
    except (ConfigError, SafeWriteError, OSError, RuntimeError, ValueError) as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return 1
