"""Collect recent automatic compactions and report aggregates without chat data."""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from collections import defaultdict
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import median
from time import monotonic, time
from typing import TypedDict

from sk8r import context, context_cache
from sk8r.safewrite import SafeWriteError, read_regular, replace_file

_SCAN_SECONDS = 5
_SCAN_ENTRIES = 4096
_SCAN_FILES = 64
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@+\[\]-]{0,95}(?:[:/][A-Za-z0-9][A-Za-z0-9_.@+\[\]-]{0,95})?")
_VERSION = re.compile(r"[0-9]{1,5}(?:\.[0-9]{1,5}){2}(?:[-+][A-Za-z0-9.-]{1,24})?")


class Observed(TypedDict):
    """The only fields emitted by the observation report."""

    tool: str
    model: str
    versions: list[str]
    automatic_events: int
    min: int
    median: int | float
    max: int
    checked_date: str


def _regular(path: Path, *, directory: bool) -> os.stat_result:
    status = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(status.st_mode) or getattr(status, "st_file_attributes", 0) & 0x400:
        raise ValueError("linked or unexpected history path")
    return status


def _candidates(tool: str, now: float, deadline: float) -> list[Path]:
    home = Path.home()
    recent: list[tuple[float, Path]] = []
    budget = _SCAN_ENTRIES

    def entries(folder: Path) -> Iterator[Path]:
        nonlocal budget
        try:
            _regular(folder, directory=True)
            with os.scandir(folder) as children:
                for child in children:
                    if budget <= 0 or monotonic() >= deadline:
                        break
                    budget -= 1
                    yield folder / child.name
        except (OSError, ValueError):
            pass

    if tool == "claude":
        folders = entries(context_cache.home("CLAUDE_CONFIG_DIR", home / ".claude") / "projects")
    elif tool == "codex":
        sessions = context_cache.home("CODEX_HOME", home / ".codex") / "sessions"
        today = date.fromtimestamp(now)
        folders = (sessions / f"{today - timedelta(days=age):%Y/%m/%d}" for age in range(31))
    else:
        return []
    for folder in folders:
        # For Codex the month/year ancestors can also be links.
        if tool == "codex":
            try:
                for parent in (folder.parent, folder.parent.parent, folder.parent.parent.parent):
                    _regular(parent, directory=True)
            except (OSError, ValueError):
                continue
        for path in entries(folder):
            if path.suffix != ".jsonl" or (tool == "codex" and not path.name.startswith("rollout-")):
                continue
            try:
                modified = _regular(path, directory=False).st_mtime
            except (OSError, ValueError):
                continue
            if modified >= now - context.SAMPLE_AGE:
                recent.append((modified, path))
    return [path for _, path in sorted(recent, reverse=True)[:_SCAN_FILES]]


def _scan(tool: str, now: float, deadline: float) -> Iterator[tuple[Path, context.Sample]]:
    for path in _candidates(tool, now, deadline):
        if monotonic() >= deadline:
            break
        try:
            records = context.read_transcript(tool, path, deadline, limit=None)
        except OSError:
            continue
        for sample in records.samples:
            if now - context.SAMPLE_AGE <= sample.at <= now and _MODEL.fullmatch(sample.usage.model):
                yield path, sample


def _save(tool: str, profiles: dict[str, set[tuple[float, int]]]) -> None:
    rows = []
    for key, samples in profiles.items():
        if len(samples) >= 3:
            expiry = int(min(at for at, _ in samples) + context.SAMPLE_AGE)
            rows.append((expiry, key, min(tokens for _, tokens in samples)))
    data = {
        key: {"point": point, "expires": expiry}
        for expiry, key, point in sorted(rows, reverse=True)[: context_cache.CACHE_ENTRIES]
    }
    path = context_cache.cache_file(tool)
    # The state root is user-configured. Inside it, refuse redirection through
    # sk8r's directories and create a private directory for the cache.
    for folder in (path.parent.parent, path.parent):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        _regular(folder, directory=True)
    current = read_regular(path)
    new = (json.dumps(data, separators=(",", ":")) + "\n").encode("ascii")
    if current != new:
        replace_file(path, current, new)


def refresh(tool: str) -> list[Observed]:
    """Refresh one local cache and return shareable aggregates."""
    return _refresh(tool, monotonic() + _SCAN_SECONDS)


def _refresh(tool: str, deadline: float) -> list[Observed]:
    if tool not in ("claude", "codex"):
        return []
    now = time()
    checked = datetime.fromtimestamp(now, UTC).date().isoformat()
    profiles: dict[str, set[tuple[float, int]]] = defaultdict(set)
    counts: dict[str, dict[tuple[object, ...], int]] = defaultdict(dict)
    versions: dict[str, set[str]] = defaultdict(set)
    for path, sample in _scan(tool, now, deadline):
        usage = sample.usage
        key = context_cache.profile_key(tool, usage, path)
        if key is not None:
            profiles[key].add((sample.at, usage.tokens))
        # Forked rollouts can repeat the same event, including across versions.
        counts[usage.model][sample.at, usage.tokens, usage.runtime, usage.window] = usage.tokens
        if usage.version and _VERSION.fullmatch(usage.version):
            versions[usage.model].add(usage.version)
    if monotonic() < deadline:
        try:
            _save(tool, profiles)
        except (OSError, ValueError, SafeWriteError):
            print(f"sk8r: could not refresh the {tool} compaction cache.", file=sys.stderr)
    return [
        Observed(
            tool=tool,
            model=model,
            versions=sorted(versions[model]),
            automatic_events=len(tokens),
            min=min(tokens.values()),
            median=median(tokens.values()),
            max=max(tokens.values()),
            checked_date=checked,
        )
        for model, tokens in sorted(counts.items())
    ]


def print_report(tools: Sequence[str], *, as_json: bool) -> None:
    """Print the requested aggregate table and refresh its local estimates."""
    deadline = monotonic() + _SCAN_SECONDS
    rows = [row for tool in tools if monotonic() < deadline for row in _refresh(tool, deadline)]
    partial = monotonic() >= deadline
    if partial:
        print("sk8r: Compaction scan was partial because it reached the time limit.", file=sys.stderr)
    if as_json:
        print(json.dumps(rows))
    elif rows:
        headings = ("Tool", "Model", "Versions", "Automatic events", "Min", "Median", "Max", "Checked (UTC)")
        cells = [
            headings,
            *[
                (
                    row["tool"],
                    row["model"],
                    ", ".join(row["versions"]) or "unknown",
                    str(row["automatic_events"]),
                    str(row["min"]),
                    str(row["median"]),
                    str(row["max"]),
                    row["checked_date"],
                )
                for row in rows
            ],
        ]
        widths = [max(map(len, column)) for column in zip(*cells, strict=True)]
        for line in cells:
            print("  ".join(value.ljust(width) for value, width in zip(line, widths, strict=True)).rstrip())
    elif not partial:
        print("No recent automatic compactions found.")
