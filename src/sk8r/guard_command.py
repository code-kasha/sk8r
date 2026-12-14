"""The ``sk8r guard`` command: user settings and restoring a saved copy of the rules."""

from __future__ import annotations

import difflib
import json
import sys
import tempfile
from argparse import Namespace
from pathlib import Path
from typing import Any

from sk8r import context_cache
from sk8r.context import Record
from sk8r.context_install import SettingsError, managed_groups, read_settings
from sk8r.guard import GUARD_VERSION, Guard, GuardError, Texts, in_agent_session, key, now, read_store, rule_path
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


def _at_terminal(action: str) -> bool:
    if not in_agent_session() and sys.stdin.isatty():
        return True
    print(f"sk8r: to {action}, run this command yourself in a terminal outside an AI chat.", file=sys.stderr)
    return False


def _changes(old: Texts, new: Texts) -> list[str]:
    lines: list[str] = []
    for file in dict.fromkeys((*old, *new)):
        before, after = old.get(file), new.get(file)
        if before != after:
            lines += difflib.unified_diff(
                (before or "").splitlines(),
                (after or "").splitlines(),
                f"saved/{file}" if before is not None else f"saved/{file} (absent)",
                f"now/{file}" if after is not None else f"now/{file} (missing)",
                lineterm="",
            )
    return lines


def _restore_candidate(root: Path, entry: dict[str, Any]) -> tuple[Texts, dict[str, bytes | None], Texts]:
    versions: list[Texts] = entry["versions"]
    flagged: int | None = entry.get("restore")
    order = reversed(range(len(versions)))
    indices = list(order) if flagged is None else [flagged, *(index for index in order if index != flagged)]
    raws: dict[str, bytes | None] = {}
    current: Texts = {}
    for index in indices:
        saved = versions[index]
        for file in saved.keys() - raws.keys():
            raw = read_regular(rule_path(root, file))
            raws[file] = raw
            current[file] = None if raw is None else raw.decode("utf-8", errors="replace").replace("\r\n", "\n")
        if any(current[file] != text for file, text in saved.items()):
            return saved, raws, current
    return {}, raws, current


def restore(args: Namespace) -> int:
    """Restore a flagged version or the newest saved version that differs."""
    if not _at_terminal("restore the rules"):
        return 1
    folder = (args.project or Path.cwd()).resolve()
    _, store = read_store()
    guard = Guard(store["projects"])
    project = guard.project(folder)
    root = project.root if project else folder
    entry = store["projects"].get(key(root))
    if entry is None:
        print(f"No rules to restore for {root}.")
        return 0
    saved, raws, current = _restore_candidate(root, entry)
    changed = [file for file, text in saved.items() if current[file] != text]
    if not changed:
        print(f"No rules to restore for {root}.")
        return 0
    print(f"{entry['project']} ({root})\nChanges that will be undone:")
    print("\n".join(_changes({f: saved[f] for f in changed}, {f: current[f] for f in changed})))
    parent = context_cache.state_directory() / "guard-evidence"
    prefix = f"{root.name}-{now().replace(':', '')}-"
    print(f"The changed files will be kept under {parent}.")
    if not _confirmed():
        print("sk8r: nothing changed.", file=sys.stderr)
        return 1
    parent.mkdir(parents=True, exist_ok=True)
    evidence = Path(tempfile.mkdtemp(prefix=prefix, dir=parent)).resolve()
    for file in changed:
        raw, approved = raws[file], saved[file]
        target = rule_path(root, file)
        if raw is not None:
            copy = rule_path(evidence, file)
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
    print(f"Replaced files kept in {evidence}.")
    print("If the change was staged or committed, check `git status` and commit the restored files.")
    return 0


def status(args: Namespace) -> int:
    """Show the hook installations and the switch for the current project."""
    folder = (args.project or Path.cwd()).resolve()
    guard = Guard({})
    project = guard.project(folder)
    root = project.root if project else folder
    state = "off" if project and guard.rules(root)[0] else "on" if project else "not-governed"
    hooks = {tool: _installation(tool) for tool in _MATCHERS}
    data = {
        "guard_version": GUARD_VERSION,
        "root": str(root),
        "state": state,
        "hooks": {tool: installed for tool, (installed, _) in hooks.items()},
        "updates_needed": [tool for tool, (_, old) in hooks.items() if old],
    }
    lines = [f"{root}: guard {'is ' + state if project else 'has no project here'}."]
    for tool, (installed, old) in hooks.items():
        if old:
            lines.append(f"{tool}: run `sk8r guard install {tool}` to update the 1.7.0 hook.")
        else:
            lines.append(f"{tool}: the hook is {'installed' if installed else 'not installed'}.")
    print(json.dumps(data, ensure_ascii=False) if args.json else "\n".join(lines))
    return 0


def obsolete(args: Namespace) -> int:
    """Keep the 1.7.0 command accepted without changing anything."""
    message = f"`sk8r guard {args.guard_action}` is no longer needed."
    if getattr(args, "json", False):
        print(json.dumps({"guard_version": GUARD_VERSION, "allowed": True, "message": message}))
    else:
        print(message)
    return 0


def allow(args: Namespace) -> int:
    """Explain the pass. The tool's hook records it using the chat identifier."""
    print(f"Now try the change again: the guard lets this chat change {args.target}.")
    print("If it is still stopped, run this command once more with nothing else in the same call.")
    return 0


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
        else:
            handler["command"] = f"{HOOK_COMMAND} {tool}"
        groups[event] = {"matcher": matcher, "hooks": [handler]}
    return groups


def _old_claude_group(group: Record) -> Record:
    return {**group, "hooks": [{**group["hooks"][0], "onFailure": "block"}]}


def _installation(tool: str) -> tuple[bool, bool]:
    try:
        hooks = read_settings(read_regular(settings_path(tool))).get("hooks", {})
        expected = hook_groups(tool)
        old = tool == "claude" and _old_claude_group(expected["PreToolUse"]) in hooks.get("PreToolUse", [])
        if old:
            expected["PreToolUse"] = _old_claude_group(expected["PreToolUse"])
        return all(group in hooks.get(event, []) for event, group in expected.items()), old
    except (OSError, ValueError, AttributeError, TypeError, SafeWriteError):
        return False, False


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
    updated = False
    for event, group in owned:
        if install and tool == "claude" and event == "PreToolUse" and group == _old_claude_group(expected[event]):
            hooks[event][hooks[event].index(group)] = expected[event]
            updated = True
        elif install and group != expected.get(event):
            raise SettingsError(f"{target} has a changed sk8r-guard hook. Run `sk8r guard uninstall {tool}` first.")
    present = {event for event, _ in owned}
    if (install and not updated and present == expected.keys()) or (not install and not owned):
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
            "The guard checks for edits to team rules, writes in other projects and removal of projects or their .git."
        )
        if args.dry_run:
            return 0
        if not args.yes and not _confirmed():
            print("sk8r: confirmation required; review the preview and use --yes.", file=sys.stderr)
            return 1
    elif not _at_terminal("remove the guard") or not _confirmed():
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
        "allow": allow,
        "approve": obsolete,
        "restore": restore,
        "forget": obsolete,
        "status": status,
        "check": obsolete,
        "install": edit_hook,
        "uninstall": edit_hook,
    }
    try:
        return actions[args.guard_action](args)
    except (SafeWriteError, OSError, RuntimeError, ValueError) as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return 1
