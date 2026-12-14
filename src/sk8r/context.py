"""Bounded transcript readers and compaction points for the chat length hook."""

from __future__ import annotations

import json
import os
import stat
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from importlib.resources import files
from pathlib import Path
from time import monotonic
from typing import Any

from sk8r.config import CONTEXT_TOOLS

CODEX_RULE_VERSION = "0.174.0"
FALLBACK = 100_000
SAMPLE_AGE = 30 * 24 * 60 * 60
CURRENT_BYTES = 1024 * 1024
HEADER_BYTES = 128 * 1024
_HISTORY_LINE_BYTES = 8 * 1024 * 1024

Record = dict[str, Any]


@dataclass(frozen=True)
class Usage:
    """Latest model-specific count, and the metadata used for comparison."""

    model: str
    tokens: int
    version: str | None
    runtime: tuple[str | None, ...]
    window: int | None = None


@dataclass(frozen=True)
class Sample:
    """An automatic compaction with a comparable count and a dated record."""

    usage: Usage
    at: float


@dataclass(frozen=True)
class Transcript:
    """Usage and compaction metadata extracted without retaining chat text."""

    current: Usage | None
    samples: list[Sample]


def table(value: object) -> Record:
    """Return a JSON or TOML table, treating other values as absent."""
    return value if isinstance(value, dict) else {}


def string(value: object) -> str | None:
    """Return a nonempty metadata string."""
    return value if isinstance(value, str) and value else None


def positive_int(value: object) -> int | None:
    """Accept positive integer token counts, excluding booleans."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _record(raw: bytes) -> Record:
    try:
        return table(json.loads(raw.decode("utf-8")))
    except (ValueError, RecursionError):
        return {}


def _is_regular(path: Path) -> bool:
    return stat.S_ISREG(path.stat().st_mode)


def read_tail(path: Path, limit: int, deadline: float, hints: tuple[bytes, ...]) -> Iterator[Record]:
    """Yield the JSON records with a hint in the last ``limit`` bytes of a transcript, oldest first."""
    if not _is_regular(path):
        return
    with path.open("rb") as stream:
        end = stream.seek(0, os.SEEK_END)
        start = max(0, end - limit)
        stream.seek(max(0, start - 1))
        previous = stream.read(1) if start else b"\n"
        # Read only the captured extent. A writer may have started a new record since seek().
        raw = stream.read(end - start)
    lines = raw.split(b"\n")
    for line in lines[0 if previous == b"\n" else 1 : -1]:
        if monotonic() >= deadline:
            return
        if any(hint in line for hint in hints):
            item = _record(line)
            if item:
                yield item


def _read_records(path: Path, limit: int | None, deadline: float, hints: tuple[bytes, ...]) -> Iterator[Record]:
    if limit is not None:
        yield from read_tail(path, limit, deadline, hints)
        return
    if not _is_regular(path):
        return
    with path.open("rb") as stream:
        remaining = stream.seek(0, os.SEEK_END)
        stream.seek(0)
        continuing_line = False
        while remaining and monotonic() < deadline:
            line = stream.readline(min(remaining, _HISTORY_LINE_BYTES))
            if not line:
                break
            remaining -= len(line)
            complete = line.endswith(b"\n")
            if complete and not continuing_line and any(hint in line for hint in hints):
                item = _record(line)
                if item:
                    yield item
            # Skip the rest of a record too large for the bounded line buffer.
            continuing_line = not complete


def _sample(usage: Usage, timestamp: object) -> Sample | None:
    if not isinstance(timestamp, str):
        return None
    try:
        at = datetime.fromisoformat(timestamp)
        return Sample(usage, at.timestamp()) if at.tzinfo is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def _claude(path: Path, limit: int | None, deadline: float) -> Transcript:
    current = None
    samples = []
    for item in _read_records(path, limit, deadline, (b'"assistant"', b'"compact_boundary"')):
        if item.get("isSidechain"):
            continue
        if item.get("subtype") == "compact_boundary":
            metadata = table(item.get("compactMetadata"))
            tokens = positive_int(metadata.get("preTokens"))
            if (
                current is not None
                and tokens
                and metadata.get("trigger") == "auto"
                and item.get("entrypoint", current.runtime[0]) == current.runtime[0]
            ):
                usage = Usage(current.model, tokens, string(item.get("version")) or current.version, current.runtime)
                if sample := _sample(usage, item.get("timestamp")):
                    samples.append(sample)
            current = None
        elif item.get("type") == "assistant":
            message = table(item.get("message"))
            model = string(message.get("model"))
            if model == "<synthetic>":
                continue
            usage = table(message.get("usage"))
            counts = [
                usage.get(key, 0) for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
            ]
            current = None
            if model and "input_tokens" in usage and all(type(count) is int and count >= 0 for count in counts):
                current = Usage(model, sum(counts), string(item.get("version")), (string(item.get("entrypoint")),))
    return Transcript(current, samples)


def _codex_metadata(path: Path) -> Record:
    if not _is_regular(path):
        return {}
    with path.open("rb") as stream:
        raw = stream.readline(HEADER_BYTES)
    item = _record(raw) if raw.endswith(b"\n") else {}
    return table(item.get("payload")) if item.get("type") == "session_meta" else {}


def _codex(path: Path, limit: int | None, deadline: float) -> Transcript:
    meta = _codex_metadata(path)
    version = string(meta.get("cli_version"))
    cwd = string(meta.get("cwd"))
    runtime = (string(meta.get("originator")), string(meta.get("model_provider")), normalized_path(cwd))
    model = None
    current = None
    regular_turn = None
    samples = []
    for item in _read_records(
        path,
        limit,
        deadline,
        (
            b'"turn_context"',
            b'"compacted"',
            b'"token_usage_record"',
            b'"token_count"',
            b'"task_started"',
            b'"turn_started"',
            b'"task_complete"',
            b'"turn_complete"',
            b'"turn_aborted"',
            b'"context_compacted"',
            b'"thread_rolled_back"',
            b'"model_reroute"',
        ),
    ):
        kind, payload = item.get("type"), table(item.get("payload"))
        if kind in ("turn_context", "token_usage_record"):
            next_model = string(payload.get("model"))
            if kind == "turn_context" or next_model:
                if next_model != model:
                    current = None
                model = next_model
        elif kind == "compacted":
            # The checkpoint has no trigger field in 0.174.0. An attributed regular turn
            # proves it is not a standalone /compact task. Require usage from that turn.
            snapshot = table(payload.get("latest_token_usage_record"))
            if regular_turn and current and snapshot.get("turn_id") == regular_turn and snapshot.get("model") == model:
                tokens = positive_int(table(snapshot.get("usage")).get("total_tokens"))
                if tokens == current.tokens and (sample := _sample(current, item.get("timestamp"))):
                    samples.append(sample)
            current = None
        elif kind == "event_msg":
            event = payload.get("type")
            if event in ("task_started", "turn_started"):
                regular_turn = string(payload.get("turn_id")) if table(payload.get("turn_attribution")) else None
            elif event in ("task_complete", "turn_complete", "turn_aborted"):
                regular_turn = None
            elif event in ("context_compacted", "thread_rolled_back", "model_reroute"):
                current = None
            elif event == "token_count" and payload.get("info") is not None:
                info = table(payload.get("info"))
                tokens = positive_int(table(info.get("last_token_usage")).get("total_tokens"))
                window = positive_int(info.get("model_context_window"))
                current = Usage(model, tokens, version, runtime, window) if model and tokens else None
    return Transcript(current, samples)


def normalized_path(value: str | None) -> str | None:
    """Give equivalent absolute paths the same spelling when comparing runtimes."""
    return os.path.normcase(os.path.normpath(value)) if value and Path(value).is_absolute() else None


def read_transcript(tool: str, path: Path, deadline: float, *, limit: int | None = CURRENT_BYTES) -> Transcript:
    """Read a capped tail by default, or stream the file when the history scan passes no limit."""
    if tool == "claude":
        return _claude(path, limit, deadline)
    if tool == "codex":
        return _codex(path, limit, deadline)
    return Transcript(None, [])


def bundled_point(tool: str, model: str) -> int | None:
    """Get a model's bundled point using only recorded evidence and its stated rule."""
    data = tomllib.loads(files("sk8r").joinpath("data", "context-limits.toml").read_text(encoding="utf-8"))
    row = table(table(data.get(tool)).get(model))
    meter = positive_int(row.get("meter_tokens"))
    if meter and row.get("rule") == "90_percent_of_resolved_window_from_95_percent_meter":
        return codex_meter_point(meter)
    return positive_int(row.get("compaction_tokens"))


def codex_meter_point(window: int) -> int:
    """Apply the pinned Codex rule to its already-discounted meter."""
    return window * 90 // 95


def resolve_point(
    tool: str, model: str, tool_point: int | None, configured: int | None, learned: int | None
) -> int | None:
    """Choose the first reliable point in the approved order."""
    if tool not in CONTEXT_TOOLS:
        return None
    return tool_point or configured or learned or bundled_point(tool, model) or FALLBACK
