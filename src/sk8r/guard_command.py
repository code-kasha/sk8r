"""The ``sk8r guard`` command: user settings and restoring a saved copy of the rules."""

from __future__ import annotations

import difflib
import json
import re
import sys
import tempfile
from argparse import Namespace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sk8r import context_cache
from sk8r.budget_hook import HOOK_COMMAND as COST_HOOK
from sk8r.context import Record
from sk8r.context_install import SettingsError, _agy_owns, managed_groups, read_settings
from sk8r.guard import GUARD_VERSION, Guard, GuardError, Texts, in_agent_session, key, now, read_store, rule_path
from sk8r.guard_hook import HOOK_COMMAND
from sk8r.instructions import check_single_name, line_end
from sk8r.safewrite import SafeWriteError, read_regular, replace_file

HOOK_TIMEOUT_SECONDS = 30
_OLD_COST_HOOK = "sk8r cost hook"
_AGY_GUARD_KEY = "sk8r-guard"
_AGY_COST_KEY = "sk8r-cost"
_AGY_BACKUPS_KEPT = 3
_AGY_BACKUP_RE = re.compile(r"hooks-(\d{8}-\d{6})(?:-(\d+))?\.json")
_MATCHERS = {
    "claude": {
        "PreToolUse": "Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell|Monitor",
        "PostToolUse": "Bash|PowerShell|Monitor",
    },
    "codex": {"PreToolUse": "^(Bash|apply_patch)$", "PostToolUse": "^Bash$"},
    "agy": {
        "PreToolUse": "write_file|edit_file|write_to_file|replace_file_content|multi_replace_file_content|run_command",
        "PostToolUse": "run_command",
    },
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
            lines.append(f"{tool}: run `sk8r guard install {tool}` to update the hooks.")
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
    if tool == "agy":
        return Path.home() / ".gemini" / "config" / "hooks.json"
    return context_cache.home("CODEX_HOME", Path.home() / ".codex") / "hooks.json"


def _agy_guard_spec() -> Record:
    return {
        event: [
            {
                "matcher": matcher,
                "hooks": [{"type": "command", "command": f"{HOOK_COMMAND} agy", "timeout": HOOK_TIMEOUT_SECONDS}],
            }
        ]
        for event, matcher in _MATCHERS["agy"].items()
    }


def _agy_cost_spec() -> Record:
    return {
        "SessionStart": [{"type": "command", "command": f"{COST_HOOK} agy", "timeout": 1}],
        "PostToolUse": [
            {
                "matcher": "read_file|view_file|run_command",
                "hooks": [{"type": "command", "command": f"{COST_HOOK} agy", "timeout": 1}],
            }
        ],
    }


def _agy_backup_key(path: Path) -> tuple[str, int]:
    match = _AGY_BACKUP_RE.fullmatch(path.name)
    assert match is not None
    return match.group(1), int(match.group(2) or 0)


def _backup_agy(old: bytes | None) -> Path | None:
    """Keep the last three copies of Antigravity's user hooks.json in sk8r's local state folder."""
    if old is None:
        return None
    folder = context_cache.state_directory() / "agy-backups"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    saved = folder / f"hooks-{stamp}.json"
    suffix = 1
    while saved.exists():
        saved = folder / f"hooks-{stamp}-{suffix}.json"
        suffix += 1
    replace_file(saved, None, old)
    existing = sorted(
        (path for path in folder.iterdir() if path.is_file() and _AGY_BACKUP_RE.fullmatch(path.name)),
        key=_agy_backup_key,
    )
    for stale in existing[:-_AGY_BACKUPS_KEPT]:
        stale.unlink(missing_ok=True)
    return saved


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


def cost_hook_groups(tool: str, command: str = COST_HOOK) -> dict[str, Record]:
    """The silent recorder shares the guard's explicit install lifecycle."""
    handler: Record = {"type": "command", "timeout": 1}
    if tool == "claude":
        handler.update(command=command, args=[tool])
    else:
        handler["command"] = f"{command} {tool}"
    matcher = "Read|Bash|PowerShell" if tool == "claude" else "^(Bash|exec_command)$"
    return {
        "SessionStart": {"matcher": "^(startup|resume)$" if tool == "claude" else "^startup$", "hooks": [handler]},
        "PostToolUse": {"matcher": matcher, "hooks": [handler.copy()]},
    }


def _installation(tool: str) -> tuple[bool, bool]:
    try:
        data = read_settings(read_regular(settings_path(tool)))
        if tool == "agy":
            installed = data.get(_AGY_GUARD_KEY) == _agy_guard_spec()
            cost_installed = data.get(_AGY_COST_KEY) == _agy_cost_spec()
            return installed, installed and not cost_installed
        hooks = data.get("hooks", {})
        expected = hook_groups(tool)
        old = tool == "claude" and _old_claude_group(expected["PreToolUse"]) in hooks.get("PreToolUse", [])
        if old:
            expected["PreToolUse"] = _old_claude_group(expected["PreToolUse"])
        installed = all(group in hooks.get(event, []) for event, group in expected.items())
        cost_installed = all(group in hooks.get(event, []) for event, group in cost_hook_groups(tool).items())
        return installed, old or (installed and (not cost_installed or bool(managed_groups(hooks, _OLD_COST_HOOK))))
    except (OSError, ValueError, AttributeError, TypeError, SafeWriteError):
        return False, False


def _edit_agy_hook(args: Namespace, target: Path) -> int:
    install = args.guard_action == "install"
    if target.parent.is_dir():
        check_single_name(target)
    old = read_regular(target)
    data = read_settings(old)
    expected_guard = _agy_guard_spec()
    expected_cost = _agy_cost_spec()
    guard_pat = re.compile(rf"\b{re.escape(HOOK_COMMAND)}\b", re.IGNORECASE)
    cost_pat = re.compile(rf"\b(?:{re.escape(COST_HOOK)}|{re.escape(_OLD_COST_HOOK)})\b", re.IGNORECASE)
    for name, value in data.items():
        if name != _AGY_GUARD_KEY and _agy_owns(value, guard_pat):
            raise SettingsError(f"{target} has a changed sk8r-guard hook. Run `sk8r guard uninstall agy` first.")
        if name != _AGY_COST_KEY and _agy_owns(value, cost_pat):
            raise SettingsError(f"{target} has a changed cost hook. Run `sk8r guard uninstall agy` first.")
    guard_present = _AGY_GUARD_KEY in data
    cost_present = _AGY_COST_KEY in data
    if install:
        if guard_present and data[_AGY_GUARD_KEY] != expected_guard:
            raise SettingsError(f"{target} has a changed sk8r-guard hook. Run `sk8r guard uninstall agy` first.")
        if cost_present and data[_AGY_COST_KEY] != expected_cost:
            raise SettingsError(f"{target} has a changed cost hook. Run `sk8r guard uninstall agy` first.")
    complete = guard_present and cost_present
    if (install and complete) or (not install and not guard_present and not cost_present):
        print(f"sk8r-guard is already {'installed in' if install else 'absent from'} {target}.")
        return 0
    if install:
        preview: Record = {_AGY_GUARD_KEY: expected_guard, _AGY_COST_KEY: expected_cost}
        data[_AGY_GUARD_KEY] = expected_guard
        data[_AGY_COST_KEY] = expected_cost
    else:
        preview = {key: data.pop(key) for key in (_AGY_GUARD_KEY, _AGY_COST_KEY) if key in data}
    print(f"{'Add sk8r-guard to' if install else 'Remove sk8r-guard from'} {target}:")
    print(json.dumps(preview, indent=2))
    if install:
        print(
            "The guard checks for edits to team rules, writes in other projects and removal of projects or their .git."
        )
        print(
            'Local cost measurement is on by default in sk8r projects and workspaces. Set [budget] measure = "off" '
            "in sk8r.toml to stop recording. The recorder hook still starts Python on each matched Read or shell call."
        )
        if args.dry_run:
            return 0
        if not args.yes and not _confirmed():
            print("sk8r: confirmation required; review the preview and use --yes.", file=sys.stderr)
            return 1
    elif not _at_terminal("remove the guard") or not _confirmed():
        print("sk8r: nothing changed.", file=sys.stderr)
        return 1
    try:
        text = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    except ValueError as exc:
        raise SettingsError(f"{target} contains a non-finite JSON number. Review it before changing hooks.") from exc
    _backup_agy(old)
    target.parent.mkdir(parents=True, exist_ok=True)
    new = text.encode("utf-8").replace(b"\n", line_end(old or b""))
    if old and old.startswith(b"\xef\xbb\xbf"):
        new = b"\xef\xbb\xbf" + new
    replace_file(target, old, new)
    print(f"Updated {target}.")
    return 0


def edit_hook(args: Namespace) -> int:
    """Add the hook to a tool's user settings, or take it out."""
    tool, install = args.tool, args.guard_action == "install"
    target = settings_path(tool)
    if tool == "agy":
        return _edit_agy_hook(args, target)
    if target.parent.is_dir():
        check_single_name(target)
    old = read_regular(target)
    data = read_settings(old)
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise SettingsError(f"The hooks in {target} must be a JSON object.")
    expected = hook_groups(tool)
    owned = managed_groups(hooks, HOOK_COMMAND)
    cost_expected = cost_hook_groups(tool)
    cost_owned = managed_groups(hooks, COST_HOOK)
    old_cost_owned = [item for item in managed_groups(hooks, _OLD_COST_HOOK) if item not in cost_owned]
    updated = False
    for event, group in owned:
        if install and tool == "claude" and event == "PreToolUse" and group == _old_claude_group(expected[event]):
            hooks[event][hooks[event].index(group)] = expected[event]
            updated = True
        elif install and group != expected.get(event):
            raise SettingsError(f"{target} has a changed sk8r-guard hook. Run `sk8r guard uninstall {tool}` first.")
    present = {event for event, _ in owned}
    cost_present = {event for event, _ in cost_owned}
    if install:
        old_cost_expected = cost_hook_groups(tool, _OLD_COST_HOOK)
        if any(group != cost_expected.get(event) for event, group in cost_owned) or any(
            group != old_cost_expected.get(event) for event, group in old_cost_owned
        ):
            raise SettingsError(f"{target} has a changed cost hook. Run `sk8r guard uninstall {tool}` first.")
        for event, group in old_cost_owned:
            if event in cost_present:
                hooks[event].remove(group)
            else:
                hooks[event][hooks[event].index(group)] = cost_expected[event]
                cost_present.add(event)
            updated = True
    all_owned = (*owned, *cost_owned, *old_cost_owned)
    complete = present == expected.keys() and cost_present == cost_expected.keys()
    if (install and not updated and complete) or (not install and not all_owned):
        print(f"sk8r-guard is already {'installed in' if install else 'absent from'} {target}.")
        return 0
    if install:
        for event, group in expected.items():
            if event not in present:
                hooks.setdefault(event, []).append(group)
        for event, group in cost_expected.items():
            if event not in cost_present:
                hooks.setdefault(event, []).append(group)
    else:
        for event, group in all_owned:
            hooks[event].remove(group)
            if not hooks[event]:
                del hooks[event]
    if not hooks:
        del data["hooks"]
    print(f"{'Add sk8r-guard to' if install else 'Remove sk8r-guard from'} {target}:")
    if install:
        preview = {
            event: [groups[event] for groups in (expected, cost_expected) if event in groups]
            for event in (*expected, *cost_expected)
        }
    else:
        preview = {event: [group for kind, group in all_owned if kind == event] for event, _ in all_owned}
    print(json.dumps(preview, indent=2))
    if install:
        print(
            "The guard checks for edits to team rules, writes in other projects and removal of projects or their .git."
        )
        print(
            'Local cost measurement is on by default in sk8r projects and workspaces. Set [budget] measure = "off" '
            "in sk8r.toml to stop recording. The recorder hook still starts Python on each matched Read or shell call."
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
        print(f"Open Codex, run /hooks, and review and trust {HOOK_COMMAND} and {COST_HOOK}.")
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
