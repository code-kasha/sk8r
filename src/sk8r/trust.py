"""Repository trust: run a project's declared commands only after the user has seen them.

A repository's ``sk8r.toml`` can make sk8r run programs. Its *command surface* is every line of
it that decides what runs, where, and what sk8r writes or contacts for it: tab and setup
commands, their folders, variants, required paths, automatic worktree setup, start-check URLs
and app-setting files and defaults. The surface is a list of stable text lines; its SHA-256 is
the fingerprint the user approves.

Approvals live per user, outside every repository (``trust.json`` beside ``defaults.toml``), so
a repository can never arrive pre-approved. Any change to the surface asks again with a diff.
Commands that only read (``status``, ``pack``, ``doctor``...) need no trust.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from sk8r.config import Config
from sk8r.safewrite import SafeWriteError, read_regular, replace_file

TRUST_VERSION = 1


class TrustError(RuntimeError):
    """The trust record cannot be read or written."""


@dataclass(frozen=True)
class Status:
    """Where a repository's command surface stands against the user's approval."""

    root: Path
    name: str
    state: str  # "trusted", "needed" (never approved) or "changed" (approved, then edited)
    fingerprint: str
    lines: tuple[str, ...]
    added: tuple[str, ...] = field(default=())
    removed: tuple[str, ...] = field(default=())

    @property
    def trusted(self) -> bool:
        """Whether the current surface is the approved one."""
        return self.state == "trusted"

    def data(self) -> dict[str, Any]:
        """Versioned, JSON-ready facts for agents."""
        return {
            "trust_version": TRUST_VERSION,
            "project": self.name,
            "root": str(self.root),
            "state": self.state,
            "fingerprint": self.fingerprint,
            "commands": list(self.lines),
            "added": list(self.added),
            "removed": list(self.removed),
            "store": str(store_path()),
        }


def store_path() -> Path:
    """``trust.json`` beside the user's ``defaults.toml`` (never inside a repository)."""
    from sk8r import defaults

    return defaults.defaults_path().parent / "trust.json"


def _value_tag(value: str) -> str:
    """A short, stable tag for a default value, so changes show without printing values."""
    return "#" + hashlib.sha256(value.encode("utf-8")).hexdigest()[:8]


@dataclass(frozen=True)
class Item:
    """One surface line, with the program and folder it runs when it is a command."""

    text: str
    program: str | None = None
    folder: PurePosixPath | None = None


def items(config: Config) -> tuple[Item, ...]:
    """Every line of ``sk8r.toml`` that decides what sk8r runs, writes or contacts for a project."""
    result: list[Item] = []
    for name, profile in config.run.items():
        folders = {tab.title: tab.dir for tab in profile.tabs}
        for path in profile.requires:
            result.append(Item(f"{name}: requires {path}"))
        for tab in profile.tabs:
            for command in tab.commands:
                text = f"{name}: tab {tab.title} in {tab.dir}: {json.dumps(list(command))}"
                result.append(Item(text, command[0], tab.dir))
            if tab.check_url:
                result.append(Item(f"{name}: start check {tab.title} -> {tab.check_url}"))
        for variant_name, variant in profile.variants.items():
            for title, commands in variant.replace.items():
                for command in commands:
                    text = f"{name} ({variant_name}): tab {title}: {json.dumps(list(command))}"
                    result.append(Item(text, command[0], folders.get(title, PurePosixPath("."))))
        for entry in profile.setup:
            if entry.sqlite_database is not None:
                result.append(Item(f"{name}: setup SQLite database {entry.sqlite_database}"))
            for command in entry.commands:
                text = f"{name}: setup {json.dumps(entry.description)} in {entry.dir}: {json.dumps(list(command))}"
                result.append(Item(text, command[0], entry.dir))
        if profile.setup_on_worktree:
            result.append(Item(f"{name}: setup runs automatically on new T3 worktrees"))
        if profile.env is not None:
            env = profile.env
            result.append(Item(f"{name}: app settings file {env.get('file', '.env')}"))
            for key, value in sorted(env.get("defaults", {}).items()):
                result.append(Item(f"{name}: app setting default {key} (value {_value_tag(str(value))})"))
    return tuple(result)


def surface(config: Config) -> tuple[str, ...]:
    """The surface's text lines, in a stable order; their hash is the fingerprint."""
    return tuple(item.text for item in items(config))


def fingerprint(lines: tuple[str, ...]) -> str:
    """The SHA-256 of the surface's lines, in order."""
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _key(root: Path) -> str:
    return os.path.normcase(str(root.resolve()))


def _read_store() -> tuple[bytes | None, dict[str, Any]]:
    path = store_path()
    try:
        raw = read_regular(path)
    except SafeWriteError as exc:
        raise TrustError(str(exc)) from exc
    if raw is None:
        return None, {"trust_version": TRUST_VERSION, "repositories": {}}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TrustError(f"{path} is not valid JSON; fix or remove it. Nothing was trusted.") from exc
    if (
        not isinstance(data, dict)
        or data.get("trust_version") != TRUST_VERSION
        or not isinstance(data.get("repositories"), dict)
    ):
        raise TrustError(f"{path} has an unknown format; fix or remove it. Nothing was trusted.")
    return raw, data


def status(config: Config) -> Status:
    """Compare the project's current command surface with the user's approval."""
    root = config.source.parent
    lines = surface(config)
    current = fingerprint(lines)
    _, data = _read_store()
    entry = data["repositories"].get(_key(root))
    if not isinstance(entry, dict) or not isinstance(entry.get("lines"), list):
        return Status(root, config.project.name, "needed", current, lines, added=lines)
    if entry.get("fingerprint") == current:
        return Status(root, config.project.name, "trusted", current, lines)
    old = tuple(str(line) for line in entry["lines"])
    added = tuple(line for line in lines if line not in old)
    removed = tuple(line for line in old if line not in lines)
    return Status(root, config.project.name, "changed", current, lines, added, removed)


def record(config: Config, how: str) -> None:
    """Approve the project's current command surface."""
    root = config.source.parent
    lines = surface(config)
    old, data = _read_store()
    data["repositories"][_key(root)] = {
        "root": str(root.resolve()),
        "project": config.project.name,
        "fingerprint": fingerprint(lines),
        "lines": list(lines),
        "approved": datetime.now(UTC).isoformat(timespec="seconds"),
        "how": how,
    }
    _write_store(old, data)


def revoke(root: Path) -> bool:
    """Remove a repository's approval; ``False`` when there was none."""
    old, data = _read_store()
    if data["repositories"].pop(_key(root), None) is None:
        return False
    _write_store(old, data)
    return True


def _write_store(old: bytes | None, data: dict[str, Any]) -> None:
    path = store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        replace_file(path, old, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    except (OSError, SafeWriteError) as exc:
        raise TrustError(f"cannot save {path}: {exc}") from exc


def after_sk8r_write(old: Config | None, new: Config, how: str) -> bool:
    """Trust a configuration sk8r itself just wrote, unless it carries unapproved commands.

    The user approved the plan that showed sk8r's own addition. Commands that were already in
    the file are trusted only if they were trusted before (or there were none), so appending a
    preset never approves someone else's commands by the way.
    """
    if old is not None and surface(old) and not status(old).trusted:
        return False
    record(new, how)
    return True


def changes(current: Status, limit: int | None = None) -> list[str]:
    """The added and removed lines, ``added: ...`` then ``removed: ...``, at most ``limit`` (G9)."""
    lines = [f"added: {line}" for line in current.added] + [f"removed: {line}" for line in current.removed]
    if limit is not None and len(lines) > limit:
        return [*lines[:limit], f"and {len(lines) - limit} more (sk8r trust lists them)"]
    return lines


def describe(current: Status, config: Config) -> str:
    """The surface for a person: commands, resolved programs, then changes nearest the prompt.

    A changed project can list dozens of commands; the changes come last so they stay on screen
    above the question instead of scrolling away (G9).
    """
    from sk8r.programs import program_name
    from sk8r.start import describe_program

    root = current.root
    heading = {
        "trusted": f"Commands for {current.name} are approved on this machine.",
        "needed": f"Commands this project will run ({current.name}, not yet approved on this machine):",
        "changed": f"Commands this project will run ({current.name}, changed since you approved them):",
    }[current.state]
    lines = [heading]
    if current.state == "changed":
        lines.append("  All commands now:")
    programs: dict[tuple[str, str], int] = {}
    for item in items(config):
        line = f"    {item.text}"
        if item.program is not None and item.folder is not None:
            folder = root.joinpath(*item.folder.parts)
            program = item.program
            resolution = describe_program(root, folder, program_name(folder, program))
            number = programs.setdefault((program, resolution), len(programs) + 1)
            line += f" [program {number}]"
        lines.append(line)
    if programs:
        lines.append("  Programs:")
        for (program, resolution), number in programs.items():
            description = resolution if resolution == program else f"{program}: {resolution}"
            lines.append(f"    {number}. {description}")
    lines.append(f"  Approvals are stored in {store_path()}, outside the repository.")
    if current.state == "changed":
        lines.append(f"  Changed since you approved them ({len(current.added)} added, {len(current.removed)} removed):")
        lines += [f"    {line}" for line in changes(current)]
    return "\n".join(lines)


def ensure(config: Config, *, how: str, yes: bool = False) -> bool:
    """Return whether the project's commands may run, asking once when they are new or changed.

    ``yes`` approves without asking; callers pass it only where the user has already seen the
    commands (``sk8r run``'s plan, ``sk8r trust --yes``). Without a terminal and without ``yes``
    the answer is no, with the command to review and approve.
    """
    try:
        current = status(config)
    except TrustError as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return False
    if current.trusted:
        return True
    print(describe(current, config), file=sys.stderr)
    if not yes:
        if not sys.stdin.isatty():
            print(
                "sk8r: these commands are not approved on this machine; review them with `sk8r trust` "
                "and approve with `sk8r trust --yes`.",
                file=sys.stderr,
            )
            return False
        print(f"Trust these commands for {current.name}? [y/N] ", end="", file=sys.stderr, flush=True)
        try:
            answer = input().strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes"):
            print("sk8r: not approved; nothing was run.", file=sys.stderr)
            return False
    try:
        record(config, how)
    except TrustError as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return False
    return True
