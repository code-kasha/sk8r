"""Local, content-free usage records and cost reports."""

from __future__ import annotations

import json
import os
import re
import stat
from argparse import Namespace
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, TypedDict, cast

from sk8r.context_hook import _settings
from sk8r.safewrite import SafeWriteError, locked, read_regular, replace_file
from sk8r.workspace_map import WORKSPACE_MAP, read_map

RETENTION = 30
_BUCKET = re.compile(r"\d{4}-\d{2}-\d{2}\.jsonl")
_IGNORE = b"*\n"


class Measurement(TypedDict):
    """The metadata of a read, startup input or command result."""

    kind: Literal["start", "read", "command"]
    path: str
    scope: str
    bytes: int
    estimated: bool


class Event(Measurement):
    """A measurement associated with a tool and session."""

    time: str
    chat: str
    tool: str


def root_for(cwd: Path) -> Path | None:
    """Use the nearest sk8r project or workspace."""
    for path in (cwd, *cwd.parents):
        if any((path / marker).is_file() for marker in ("sk8r.toml", WORKSPACE_MAP)):
            return path
    return None


def enabled(root: Path) -> bool:
    """Read the measurement switch without loading defaults or the full project schema."""
    budget = _settings(root / "sk8r.toml", toml=True).get("budget", {})
    return isinstance(budget, dict) and budget.get("measure", "on") == "on"


def private_name(root: Path) -> str | None:
    """Respect the workspace map's name-only treatment of private projects."""
    return next((name for path, name in private_projects(root) if root.is_relative_to(path)), None)


def private_projects(root: Path) -> list[tuple[Path, str]]:
    """Collect the private project boundaries relevant to this workspace."""
    private = []
    for parent in (root, *root.parents):
        source = parent / WORKSPACE_MAP
        if source.is_file():
            for entry in read_map(source, strict=True):
                if isinstance(entry.note, str) and entry.note.lstrip().casefold().startswith("private:"):
                    private.append((entry.path.resolve(), entry.name))
    return private


def directory(root: Path, *, create: bool = False) -> Path:
    """Find the local usage directory without following directory links."""
    path = root
    for name in (".sk8r", "usage"):
        path /= name
        if create:
            path.mkdir(exist_ok=True)
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise SafeWriteError("Usage storage must be a real project directory.")
    return path


def buckets(folder: Path, now: datetime, *, clear: bool = False) -> list[Path]:
    """Prune expired UTC day buckets and return the remaining files."""
    cutoff = (now.date() - timedelta(days=RETENTION - 1)).isoformat() + ".jsonl"
    kept = []
    for path in sorted(folder.iterdir()):
        if not _BUCKET.fullmatch(path.name):
            continue
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400 or info.st_nlink != 1:
            continue
        if clear or path.name < cutoff:
            path.unlink()
        else:
            kept.append(path)
    return kept


def record(root: Path, tool: str, chat: str, measurements: list[Measurement], *, now: datetime | None = None) -> None:
    """Write only metadata. Run under a short lock shared by readers and clear."""
    now = now or datetime.now(UTC)
    folder = directory(root, create=bool(measurements))
    if not folder.is_dir():
        return
    if measurements:
        ignore = folder / ".gitignore"
        old = read_regular(ignore)
        if old is None:
            replace_file(ignore, None, _IGNORE)
        elif old != _IGNORE:
            return
    with locked(folder, wait=0.04):
        kept = buckets(folder, now)
        if not measurements:
            return
        target = folder / (now.date().isoformat() + ".jsonl")
        flags = os.O_WRONLY | os.O_APPEND | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        if target not in kept:
            flags |= os.O_CREAT | os.O_EXCL
        payload = "".join(
            json.dumps(dict(item, time=now.isoformat(), chat=chat, tool=tool)) + "\n" for item in measurements
        ).encode("utf-8")
        with os.fdopen(os.open(target, flags, 0o600), "ab") as stream:
            stream.write(payload)


def _events(path: Path) -> list[Event]:
    events = []
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            try:
                entry = json.loads(line)
                if (
                    isinstance(entry, dict)
                    and type(entry.get("bytes")) is int
                    and entry["bytes"] >= 0
                    and type(entry.get("estimated")) is bool
                    and all(
                        isinstance(entry.get(key), str) for key in ("time", "chat", "tool", "kind", "path", "scope")
                    )
                ):
                    events.append(cast(Event, entry))
            except (ValueError, RecursionError):
                continue
    return events


def _estimate(size: float) -> str:
    return f"~{size / 4:,.0f} tokens"


def _records(root: Path) -> tuple[str, ...]:
    from sk8r.config import ConfigError, load_config

    patterns = (
        "AGENTS.md",
        "CLAUDE.md",
        "TEAM.md",
        "TODO.md",
        "DESIGN.md",
        "README.md",
        "log.md",
        "todos/**",
        "archive/**",
        "research/**",
        "docs/context-pack*.md",
    )
    try:
        return (*patterns, *load_config(root).records())
    except ConfigError:
        return patterns


def _report(root: Path, args: Namespace, events: list[Event]) -> None:
    from fnmatch import fnmatchcase

    if args.since is None:
        codex_chat = None if "CLAUDECODE" in os.environ else os.getenv("CODEX_THREAD_ID")
        chat = args.chat or os.getenv("SK8R_COST_CHAT") or codex_chat or os.getenv("CLAUDE_SESSION_ID")
        if chat is None and events:
            chat = max(events, key=lambda event: event["time"])["chat"]
            print("Chat ID unavailable. Showing the most recently recorded chat.")
        events = [event for event in events if event["chat"] == chat]
        if chat:
            print(f"Chat {chat}")
    if not events:
        print("No usage recorded for this selection.")
        return
    chats = len({(event["tool"], event["chat"]) for event in events})
    starts = [event for event in events if event["kind"] == "start"]
    startup = sum(event["bytes"] for event in starts)
    total = sum(event["bytes"] for event in events)
    if args.since is None:
        print(f"Start cost estimate: {_estimate(startup)}")
    else:
        started = len({(event["tool"], event["chat"]) for event in starts})
        average_start = _estimate(startup / started) if started else "no starts recorded"
        print(f"{chats} chats. Average start cost: {average_start}. Average total: {_estimate(total / chats)}.")
    reads = [event for event in events if event["kind"] == "read"]
    if reads:
        print("Largest reads")
        for event in sorted(reads, key=lambda row: row["bytes"], reverse=True)[:5]:
            source = ", estimated bytes" if event["estimated"] else ""
            print(f"  {event['path']} ({event['scope']}{source})  {_estimate(event['bytes'])}")
    patterns = _records(root)
    whole = Counter(
        event["path"]
        for event in reads
        if event["scope"] == "whole" and any(fnmatchcase(event["path"], pattern) for pattern in patterns)
    )
    print("Whole-file reads of records")
    for path, count in whole.most_common():
        print(f"  {path}  {count}")
    if not whole:
        print("  None")
    if args.since is not None:
        print("Repeated reads")
        for path, count in Counter(event["path"] for event in reads).most_common(5):
            if count > 1:
                print(f"  {path}  {count}")
    print(f"Total estimate: {_estimate(total)}")


def days(value: str) -> int:
    """Parse a bounded report window such as 7d."""
    if re.fullmatch(r"[1-9][0-9]?d", value) and int(value[:-1]) <= RETENTION:
        return int(value[:-1])
    from argparse import ArgumentTypeError

    raise ArgumentTypeError(f"use a day count from 1d to {RETENTION}d")


def command(args: Namespace) -> int:
    """Report or remove the current project's measurements."""
    import sys

    root = root_for(Path.cwd())
    if root is None:
        print("No project or workspace found.")
        return 1
    try:
        if args.cost_action != "clear" and (name := private_name(root)):
            print(name)
            return 0
        folder = directory(root)
        now = datetime.now(UTC)
        events = []
        if folder.is_dir():
            with locked(folder, wait=1):
                paths = buckets(folder, now, clear=args.cost_action == "clear")
                if args.cost_action != "clear":
                    events = [event for path in paths for event in _events(path)]
        if args.cost_action == "clear":
            print("Cleared local usage measurements.")
            return 0
        if args.since is not None:
            cutoff = (now - timedelta(days=args.since)).isoformat()
            events = [event for event in events if event["time"] >= cutoff]
        _report(root, args, events)
        print(
            "With guard hooks in sk8r projects and workspaces, cost covers startup files and sk8r hook output, "
            "Claude Read, simple shell reads and sk8r command output.\n"
            "It misses tool overhead, pasted and attached content, web results, chat history and model output. "
            "Estimates use bytes ÷ 4. Check /context for actual usage."
        )
        return 0
    except (OSError, ValueError, TypeError, SafeWriteError) as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return 1
