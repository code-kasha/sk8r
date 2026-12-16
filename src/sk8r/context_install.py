"""Preview and journal project-local context hook changes."""

from __future__ import annotations

import json
import re
import stat
import sys
from argparse import Namespace
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from sk8r import context_cache, context_history, journal
from sk8r.config import CONTEXT_TOOLS
from sk8r.context import Record
from sk8r.context_hook import HOOK_COMMAND, HOOK_TIMEOUT_SECONDS
from sk8r.git import GitError, find_root
from sk8r.instructions import check_single_name, line_end
from sk8r.safewrite import SafeWriteError, locked, read_regular, replace_file

_TARGETS = {"claude": ".claude/settings.local.json", "codex": ".codex/hooks.json", "agy": ".agents/hooks.json"}
_AGY_HOOK_KEY = "sk8r-context"
_EVENT = "UserPromptSubmit"
_START = "SessionStart"
_STARTUP = "^startup$"
_OWNED = re.compile(rf"\b{HOOK_COMMAND}\b|\bsk8r(?:\.exe)?\s+context\s+hook\b", re.IGNORECASE)
HookStatus = Literal["missing", "outdated", "current"]


class SettingsError(ValueError):
    """The project settings do not describe an unambiguous hook configuration."""


@dataclass(frozen=True)
class Plan:
    """The bytes and parent identity the user is approving."""

    old: bytes | None
    new: bytes | None
    parent: tuple[int, int] | None
    status: HookStatus


def _group(tool: str, event: str = _EVENT) -> Record:
    handler: Record = {"type": "command", "timeout": HOOK_TIMEOUT_SECONDS, "async": False}
    if tool == "claude":
        handler.update(command=HOOK_COMMAND, args=[tool], onFailure="continue")
    else:
        handler["command"] = f"{HOOK_COMMAND} {tool}"
    group: Record = {"hooks": [handler]}
    if event == _START:
        group["matcher"] = "^(startup|compact)$"
    return group


def _directory(path: Path) -> tuple[int, int] | None:
    try:
        status = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(status.st_mode) or getattr(status, "st_file_attributes", 0) & 0x400:
        raise SafeWriteError(f"{path} must be a real project directory.")
    return status.st_dev, status.st_ino


def _agy_spec() -> Record:
    return {_START: [{"type": "command", "command": f"{HOOK_COMMAND} agy", "timeout": HOOK_TIMEOUT_SECONDS}]}


def _agy_owns(spec: object, owned: re.Pattern[str]) -> bool:
    if not isinstance(spec, dict):
        return False
    for event, entries in spec.items():
        if event == "enabled" or not isinstance(entries, list):
            continue
        for item in entries:
            if not isinstance(item, dict):
                continue
            nested = item.get("hooks")
            handlers = nested if isinstance(nested, list) else [item]
            if any(
                isinstance(handler, dict)
                and isinstance(handler.get("command"), str)
                and owned.search(handler["command"])
                for handler in handlers
            ):
                return True
    return False


def _check_scope(tool: str, target: Path) -> None:
    if tool == "agy":
        default = Path.home() / ".gemini" / "config"
        configured = default
    else:
        default = Path.home() / f".{tool}"
        configured = context_cache.home("CLAUDE_CONFIG_DIR" if tool == "claude" else "CODEX_HOME", default)
    try:
        overlaps = target.parent.resolve() in (default.resolve(), configured.resolve())
    except RuntimeError as exc:
        raise SafeWriteError("Could not resolve the project or user settings directory.") from exc
    if overlaps:
        raise SafeWriteError("The project hook directory is also a user settings directory.")


def _unique_object(pairs: list[tuple[str, object]]) -> Record:
    data: Record = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("duplicate JSON field")
        data[key] = value
    return data


def _invalid_constant(_: str) -> None:
    raise ValueError("invalid JSON number")


def read_settings(raw: bytes | None) -> Record:
    """Read a tool's JSON settings strictly; an absent file is an empty object."""
    try:
        data = (
            json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
            if raw is not None
            else {}
        )
    except (ValueError, RecursionError) as exc:
        raise SettingsError("Settings must be valid UTF-8 JSON with unique object keys.") from exc
    if not isinstance(data, dict):
        raise SettingsError("Settings must be a JSON object.")
    return data


def managed_groups(hooks: Record, command: str | None = None) -> list[tuple[str, Record]]:
    """The matcher groups that run sk8r's context hook, or another sk8r hook named ``command``."""
    owned = re.compile(rf"\b{re.escape(command)}\b", re.IGNORECASE) if command else _OWNED
    found = []
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            raise SettingsError("Each hook event must contain a list of matcher groups.")
        for group in groups:
            handlers = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(handlers, list) or any(not isinstance(handler, dict) for handler in handlers):
                raise SettingsError("Each matcher group must contain a list of hook objects.")
            if any(
                isinstance(handler.get("command"), str) and owned.search(handler["command"]) for handler in handlers
            ):
                found.append((event, group))
    return found


def _plan_agy(target: Path, *, install: bool) -> Plan:
    parent = _directory(target.parent)
    _check_scope("agy", target)
    check_single_name(target)
    old = read_regular(target)
    data = read_settings(old)
    expected = _agy_spec()
    for key, value in data.items():
        if key != _AGY_HOOK_KEY and _agy_owns(value, _OWNED):
            raise SettingsError("Found a changed or ambiguous sk8r context hook. Review it in the settings file.")
    present = _AGY_HOOK_KEY in data
    if present and data[_AGY_HOOK_KEY] != expected:
        raise SettingsError("Found a changed or ambiguous sk8r context hook. Review it in the settings file.")
    status: HookStatus = "current" if present else "missing"
    if (install and status == "current") or (not install and status == "missing"):
        return Plan(old, old, parent, status)
    if install:
        data[_AGY_HOOK_KEY] = expected
    else:
        del data[_AGY_HOOK_KEY]
    text = json.dumps(data, indent=2, ensure_ascii=True, allow_nan=False) + "\n"
    new = text.encode("utf-8").replace(b"\n", line_end(old or b""))
    if old and old.startswith(b"\xef\xbb\xbf"):
        new = b"\xef\xbb\xbf" + new
    return Plan(old, new, parent, status)


def _plan(tool: str, target: Path, *, install: bool) -> Plan:
    if tool == "agy":
        return _plan_agy(target, install=install)
    parent = _directory(target.parent)
    _check_scope(tool, target)
    check_single_name(target)
    old = read_regular(target)
    data = read_settings(old)
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict):
        raise SettingsError("Settings must use a JSON object for hooks.")
    managed = managed_groups(hooks)
    expected = {event: _group(tool, event) for event in (_EVENT, _START)}
    owned = {}
    for event, group in managed:
        definition = json.dumps(group, sort_keys=True)
        current = expected.get(event)
        legacy = event == _START and definition == json.dumps({**expected[_START], "matcher": _STARTUP}, sort_keys=True)
        if event in owned or (not legacy and (current is None or definition != json.dumps(current, sort_keys=True))):
            raise SettingsError("Found a changed or ambiguous sk8r context hook. Review it in the settings file.")
        owned[event] = group
    status: HookStatus = "missing" if not owned else "current" if owned == expected else "outdated"
    if (install and status == "current") or (not install and status == "missing"):
        return Plan(old, old, parent, status)
    if install:
        data.setdefault("hooks", hooks)
        for event, group in expected.items():
            if event not in owned:
                hooks.setdefault(event, []).append(group)
            elif owned[event] != group:
                groups = hooks[event]
                groups[groups.index(owned[event])] = group
    else:
        for event, group in owned.items():
            hooks[event].remove(group)
            if not hooks[event]:
                del hooks[event]
    text = json.dumps(data, indent=2, ensure_ascii=True, allow_nan=False) + "\n"
    new = text.encode("utf-8").replace(b"\n", line_end(old or b""))
    if old and old.startswith(b"\xef\xbb\xbf"):
        new = b"\xef\xbb\xbf" + new
    return Plan(old, new, parent, status)


def hook_status(root: Path, tool: str) -> HookStatus:
    """Check this project's hook definition without writing settings or refreshing observations."""
    return _plan(tool, root / _TARGETS[tool], install=True).status


def _trust_steps() -> None:
    print(
        "In the Codex CLI, open this project and approve the project trust prompt. "
        f"Then run /hooks, review the UserPromptSubmit and SessionStart hooks ({HOOK_COMMAND} codex) "
        "in .codex/hooks.json, and trust that hook configuration.\n"
        "T3 Code shows Codex hook warnings from version 0.1.16."
    )


def _record_change(
    root: Path, target: Path, before: bytes | None, after: bytes, parent: tuple[int, int] | None, label: str
) -> None:
    try:
        journal.record(root, target, "created" if before is None else "modified", before, after, command=label)
    except (GitError, OSError, ValueError, SafeWriteError) as exc:
        try:
            if _directory(target.parent) != parent or read_regular(target) != after:
                raise SafeWriteError("settings changed concurrently")
            if before is None:
                target.unlink()
            else:
                replace_file(target, after, before)
        except (OSError, SafeWriteError) as rollback_error:
            raise SafeWriteError(
                f"Could not journal the change or restore {target}. Review it manually."
            ) from rollback_error
        raise SafeWriteError("Could not journal the change. The original settings were restored.") from exc


def _apply(root: Path, target: Path, tool: str, plan: Plan, action: str) -> None:
    assert plan.new is not None
    journal.check_writable(root)
    if _directory(target.parent) != plan.parent:
        raise SafeWriteError("The settings directory changed while sk8r was working. Run the command again.")
    _check_scope(tool, target)
    check_single_name(target)
    if read_regular(target) != plan.old:
        raise SafeWriteError("The settings file changed while sk8r was working. Run the command again.")
    parent = plan.parent
    if plan.parent is None:
        target.parent.mkdir()
        parent = _directory(target.parent)
    try:
        replace_file(target, plan.old, plan.new)
        _record_change(root, target, plan.old, plan.new, parent, f"sk8r context {action} {tool}")
    except (OSError, SafeWriteError):
        if plan.parent is None:
            with suppress(OSError, SafeWriteError):
                if _directory(target.parent) == parent:
                    target.parent.rmdir()
        raise


def command(args: Namespace) -> int:
    """Report observations or install/remove project-level context hooks."""
    if args.context_action == "observed":
        context_history.print_report((args.tool,) if args.tool else CONTEXT_TOOLS, as_json=args.json)
        return 0
    action, tool = args.context_action, args.tool
    install = action == "install"
    relative = _TARGETS[tool]
    try:
        root = find_root(args.project or Path.cwd()).resolve()
        target = root / relative
        plan = _plan(tool, target, install=install)
        changed = plan.new != plan.old
        if changed:
            if tool == "agy":
                print(f"{action.capitalize()} sk8r's {_START} hook in {relative}.")
                print(json.dumps({_AGY_HOOK_KEY: _agy_spec()}, indent=2))
            else:
                print(f"{action.capitalize()} sk8r's {_EVENT} and {_START} hooks in {relative}.")
                print(json.dumps({event: _group(tool, event) for event in (_EVENT, _START)}, indent=2))
        else:
            print(f"sk8r's context hooks are already {'installed in' if install else 'absent from'} {relative}.")
        if args.dry_run:
            if install and tool == "codex":
                _trust_steps()
            return 0
        if changed and not args.yes:
            try:
                confirmed = sys.stdin.isatty() and input("Apply this change? [y/N] ").strip().lower() in ("y", "yes")
            except EOFError:
                confirmed = False
            if not confirmed:
                print("sk8r: confirmation required; review the preview and use --yes.", file=sys.stderr)
                return 1
        if changed:
            with locked(root):
                _apply(root, target, tool, plan, action)
            print(f"Updated {relative}.")
        if install:
            context_history.refresh(tool)
            if tool == "codex":
                _trust_steps()
        return 0
    except (GitError, OSError, RecursionError, ValueError, SafeWriteError) as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return 1
