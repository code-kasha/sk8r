"""``sk8r pack``: refresh the generated block of the context pack.

Only the bytes between one start-marker line and one end-marker line are
replaced; every other byte of the file is kept as it is. Reading the facts
(:func:`gather_facts`), rendering (:func:`render_lines`, :func:`build`) and
writing (:func:`write_pack`) are separate, and rendering is pure: the same facts
and the same file always give the same bytes.

The block holds no clock, no HEAD SHA and no note about uncommitted changes, so
it changes only when a fact of the plan changes: committing the refreshed pack,
or anything else, leaves ``sk8r pack --check`` at 0. The one exception is opt-in:
``pack.recent_commits`` above 0 (default 0) adds a commit list, which changes
with every commit and therefore puts a pack change in every commit.

Marker rule: a marker is a whole line. A line counts when, apart from its line
ending and trailing spaces or tabs, it equals the configured marker, starting in
the first column. A marker mentioned inside a sentence or an indented example
does not count; one alone on a line inside a fenced code block does, because
this is not a Markdown parser and never guesses which of two markers is meant.
"""

from __future__ import annotations

import re
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sk8r import pulse
from sk8r.config import PackSettings
from sk8r.git import GitError, run_git_bytes
from sk8r.instructions import check_single_name
from sk8r.journal import record_pack_refresh
from sk8r.paths import PathError, resolve_inside
from sk8r.records import RecordsBranchError
from sk8r.safewrite import SafeWriteError, read_regular, replace_file
from sk8r.status import Snapshot, gather_snapshot

_BOM = b"\xef\xbb\xbf"
_SHORT = 7  # the short SHA length `sk8r status` uses


class PackError(Exception):
    """The pack cannot be refreshed; nothing was written."""


@dataclass(frozen=True)
class PackFacts:
    """Everything the block shows. A later source (the index snapshot) fills the same shape."""

    status: dict  # the `sk8r status` model, status_version 1
    names: dict[str, str]  # assignee -> display name
    commits: tuple[tuple[str, str], ...]  # (full SHA, subject), newest first; empty unless recent_commits > 0
    settings: PackSettings
    folders: tuple[tuple[str, str, str], ...] = ()  # (name, declared location, holds) from [folders], Phase 8


@dataclass(frozen=True)
class PackSkip:
    """Refresh does not apply here (not the records branch); nothing was read or written."""

    reason: str


@dataclass(frozen=True)
class PackPlan:
    """The refresh worked out in memory: the pack's bytes as read and as they would be written."""

    root: Path
    target: Path
    label: str  # the repository-relative path, for messages
    old_bytes: bytes
    new_bytes: bytes
    block: str  # the new block with "\n" line endings
    size: int  # bytes of the whole file after the refresh
    limit: int

    @property
    def changed(self) -> bool:
        """Whether the refresh would change the file at all."""
        return self.new_bytes != self.old_bytes


# --- facts ---------------------------------------------------------------


def gather_facts(snapshot: Snapshot) -> PackFacts:
    """Add what the block needs beyond the status model. Read-only.

    Recent commits are read only when ``pack.recent_commits`` is above 0; they make
    the block change with every commit.
    """
    root, config, data = snapshot.root, snapshot.config, snapshot.data
    records = data["source"]["branch"]
    if config.pulse and not data.get("pulse"):
        found = pulse.judge(root, config, snapshot.joined(), snapshot.plan_text, records)
        if found is not None:
            data = {**data, "pulse": found.facts()}
    count = config.pack.recent_commits
    commits: tuple[tuple[str, str], ...] = ()
    if count:
        raw = run_git_bytes(
            [
                "-c",
                "i18n.logOutputEncoding=UTF-8",
                "log",
                "-z",
                f"--max-count={count}",
                "--format=%H%x00%s",
                f"refs/heads/{records}",
                "--",
            ],
            root,
        )
        fields = [item.decode("utf-8", errors="replace") for item in raw.split(b"\0")]
        commits = tuple(zip(fields[0::2], fields[1::2]))
    names = {mate.model or key: mate.display_name for key, mate in config.teammates.items()}
    folders = tuple((name, spec.declared(), spec.holds) for name, spec in config.folders.items())
    return PackFacts(status=data, names=names, commits=commits, settings=config.pack, folders=folders)


# --- rendering (pure) ----------------------------------------------------


def _text(value: str) -> str:
    """Human text on one line: line breaks become spaces, nothing else changes."""
    return re.sub(r"[\r\n]+", " ", value)


def _cell(value: str) -> str:
    """Human text inside a table cell: a pipe would start a new column."""
    return _text(value).replace("|", "\\|")


def _code(value: str) -> str:
    """A code span that survives backticks in its content."""
    value = _text(value)
    fence = "`" * (max((len(run) for run in re.findall(r"`+", value)), default=0) + 1)
    pad = " " if value.startswith("`") or value.endswith("`") else ""
    return f"{fence}{pad}{value}{pad}{fence}"


def _source(facts: PackFacts) -> str:
    """Name the source only; a HEAD SHA or a dirty note would make every commit a pack change."""
    source = facts.status["source"]
    if source["kind"] in ("working-tree", "index"):
        return f"the working tree on {_code(source['branch'])}"
    return _text(source["label"])


def render_lines(facts: PackFacts) -> list[str]:
    """The block's lines, without the final size line."""
    data, settings = facts.status, facts.settings
    plan = data["source"]["plan"]

    def ref(item: dict[str, Any]) -> str:
        return _code(f"{item.get('file') or plan}:{item['line']}")

    def name(assignee: str | None) -> str:
        return _text(facts.names.get(assignee, assignee)) if assignee else "Unassigned"

    def title(task: str) -> str:
        # G3: the `file:line` reference stays whole; only the title is cut.
        limit = settings.max_task_chars
        if limit and len(task) > limit:
            task = task[: max(limit - 1, 1)].rstrip() + "…"
        return _text(task)

    progress = data["progress"]
    lines = [
        f"Generated by `sk8r pack` from {_source(facts)}. Edit outside these markers only; the block between them is replaced on every refresh.",
        "",
        (
            f"**Progress:** {progress['completed']}/{progress['total']} tasks done. **Current phase:** "
            f"{_text(data['current_phase']) if data['current_phase'] else 'none (no unfinished phase)'}"
        ),
        "",
    ]
    if current_pulse := data.get("pulse"):
        lines[:0] = [pulse.status_line(current_pulse), ""]
    phases = [phase for phase in data["phases"] if phase["total"]]
    if phases:
        lines += ["| Phase | Done | Total |", "| --- | ---: | ---: |"]
        lines += [f"| {_cell(phase['title'])} | {phase['completed']} | {phase['total']} |" for phase in phases]
    else:
        lines.append(f"No phases found in {_code(plan)}.")
    lines += ["", "**Next tasks**", ""]
    for group in data["next_tasks"]:
        lines.append(f"- {name(group['assignee'])}")
        lines += [f"  - {ref(task)} {title(task['task'])}" for task in group["tasks"]]
    if not data["next_tasks"]:
        lines.append("None.")
    lines += ["", "**Open branch locks**", ""]
    lines += [
        f"- {_code(task['branch'])} · {name(task['assignee'])} · {ref(task)} {title(task['task'])}"
        for task in data["locks"]
    ] or ["None."]
    lines += ["", "**Warnings**", ""]
    warnings = data["warnings"]
    warning_limit = 5
    lines += [
        f"- {_code(warning['code'])} " + (f"{ref(warning)} " if warning["line"] else "") + _text(warning["message"])
        for warning in warnings[:warning_limit]
    ] or ["None."]
    if len(warnings) > warning_limit:
        lines.append(f"- and {len(warnings) - warning_limit} more; see `sk8r status`")
    if facts.folders:
        # Declared locations only: the same on every machine, so the block stays stable. The live
        # backup state is in `sk8r status` and `sk8r checkpoint guard`.
        lines += ["", "**Folders outside the project** (back up before changing: `sk8r checkpoint guard`)", ""]
        lines += [
            f"- {_code(name)} {_code(where)}" + (f": {_text(holds)}" if holds else "")
            for name, where, holds in facts.folders
        ]
    if settings.recent_commits:
        lines += ["", f"**Recent commits on {_code(data['source']['branch'])}**", ""]
        lines += [f"- {_code(sha[:_SHORT])} {_text(subject)}" for sha, subject in facts.commits] or ["None."]
    lines.append("")
    return lines


def size_line(size: int, limit: int) -> str:
    """Return the block's last line: the whole file's size in bytes against the limit."""
    return f"Size: {size} bytes (limit {limit})."


def _is_marker(line: bytes, marker: bytes) -> bool:
    return line.rstrip(b" \t\r\n") == marker.rstrip(b" \t")


def _file_lines(content: bytes):
    """Yield ``(number, start, end, line)`` for each line; ``end`` is past its newline."""
    start, number = 0, 1
    while start < len(content):
        newline = content.find(b"\n", start)
        end = len(content) if newline < 0 else newline + 1
        line = content[start:end]
        yield number, start, end, line.removeprefix(_BOM) if start == 0 else line
        start, number = end, number + 1


def find_block(content: bytes, settings: PackSettings, label: str = "the pack") -> tuple[int, int]:
    """Return the byte range between the markers, or raise :class:`PackError` naming what is wrong."""
    markers = {"start": settings.start_marker, "end": settings.end_marker}
    for kind, marker in markers.items():
        if "\n" in marker or "\r" in marker or not marker.strip() or marker != marker.lstrip():
            raise PackError(
                f"pack.{kind}_marker must be one line that does not start with a space; fix sk8r.toml. Nothing written."
            )
    found: dict[str, list[tuple[int, int, int]]] = {"start": [], "end": []}
    mentions: dict[str, list[int]] = {"start": [], "end": []}
    for number, start, end, line in _file_lines(content):
        for kind, marker in markers.items():
            encoded = marker.encode("utf-8")
            if _is_marker(line, encoded):
                found[kind].append((number, start, end))
            elif encoded.rstrip(b" \t") in line:
                mentions[kind].append(number)
    problems = []
    for kind, marker in markers.items():
        where = [number for number, _, _ in found[kind]]
        if not where:
            problem = f"{kind} marker not found: {marker}"
            if mentions[kind]:
                problem += f" (line {', '.join(map(str, mentions[kind]))} mentions it, but a marker must be a whole line starting in the first column)"
            problems.append(problem)
        elif len(where) > 1:
            problems.append(f"{kind} marker found {len(where)} times, on lines {', '.join(map(str, where))}: {marker}")
    if not problems and found["end"][0][0] < found["start"][0][0]:
        problems.append(
            f"end marker (line {found['end'][0][0]}) comes before the start marker (line {found['start'][0][0]})"
        )
    if problems:
        raise PackError(
            "\n".join(
                [f"{label}: {problem}" for problem in problems]
                + [
                    "The generated block needs exactly one pair of marker lines, each alone on its line, in this order:",
                    settings.start_marker,
                    settings.end_marker,
                    "Paste them where the block belongs. Nothing written.",
                ]
            )
        )
    return found["start"][0][2], found["end"][0][1]


def build(content: bytes, facts: PackFacts, label: str = "the pack") -> tuple[bytes, str, int]:
    r"""Return the refreshed file bytes, the block text (``\n`` endings) and the final size.

    The size line states the size of the whole file, and its own digits are
    part of that size, so it is solved until the stated and the real size agree.
    """
    settings = facts.settings
    begin, finish = find_block(content, settings, label)
    before, after = content[:begin], content[finish:]
    crlf = (before + after).count(b"\r\n")
    newline = "\r\n" if crlf > (before + after).count(b"\n") - crlf else "\n"
    body = render_lines(facts)
    markers = [settings.start_marker.encode("utf-8"), settings.end_marker.encode("utf-8")]

    def block(size: int) -> str:
        lines = [*body, size_line(size, settings.max_bytes)]
        # No generated line may itself be a marker line; a backslash keeps it visible but inert.
        return "".join(
            ("\\" + line if any(_is_marker(line.encode("utf-8"), marker) for marker in markers) else line) + "\n"
            for line in lines
        )

    size = 0
    for _ in range(64):
        text = block(size)
        new = before + text.replace("\n", newline).encode("utf-8") + after
        if len(new) == size:
            return new, text, size
        size = len(new)
    raise PackError(f"{label}: the size line did not settle; nothing written.")  # pragma: no cover - sizes only grow


# --- planning and writing ------------------------------------------------


def plan_pack(project: Path) -> PackPlan | PackSkip:
    """Read and validate everything and work out the new file; changes nothing."""
    try:
        snapshot = gather_snapshot(project)
    except RecordsBranchError as exc:
        return PackSkip(str(exc))
    return plan_from_snapshot(snapshot)


def plan_from_snapshot(snapshot: Snapshot) -> PackPlan | PackSkip:
    """:func:`plan_pack` for a snapshot already read, so ``sk8r status`` can compare without reading twice."""
    data, config = snapshot.data, snapshot.config
    if not data.get("task_list", {}).get("available", True):
        return PackSkip("No task list; run sk8r pack init to adopt the context pack.")
    records, branch = data["source"]["branch"], data["checkout"]["branch"]
    if branch != records:
        here = f"branch {branch!r}" if branch else f"a detached HEAD ({data['checkout']['head'][:_SHORT]})"
        return PackSkip(f"nothing to do on {here}: the pack is refreshed only on the records branch {records!r}.")
    if data["source"]["kind"] != "working-tree":
        raise PackError(
            "no sk8r.toml in the working tree; `sk8r pack` needs this repository's settings. Nothing written."
        )
    label = str(config.project.pack)
    try:
        resolve_inside(snapshot.root, config.project.pack)
    except PathError as exc:
        raise PackError(f"{label} {exc}; nothing written.") from exc
    target = snapshot.root.joinpath(*config.project.pack.parts)
    old = read_regular(target)
    if old is None and not config.project.pack_explicit:
        return PackSkip("No context pack; run sk8r pack init to adopt it.")
    if old is None:
        raise PackError(
            f"{label} does not exist. Create it with your own text and these two lines where the generated block belongs:\n"
            f"{config.pack.start_marker}\n{config.pack.end_marker}\nNothing written."
        )
    new, block, size = build(old, gather_facts(snapshot), label)
    return PackPlan(
        root=snapshot.root,
        target=target,
        label=label,
        old_bytes=old,
        new_bytes=new,
        block=block,
        size=size,
        limit=config.pack.max_bytes,
    )


def write_pack(plan: PackPlan) -> None:
    """Replace the pack atomically if it still holds the bytes that were read. Never stages."""
    try:
        check_single_name(plan.target)
        if plan.changed:
            # Undo evidence is optional. A damaged or unwritable journal must not block the refresh.
            with suppress(
                AttributeError, GitError, KeyError, OSError, RecursionError, SafeWriteError, TypeError, ValueError
            ):
                record_pack_refresh(plan.root, plan.target, plan.old_bytes, plan.new_bytes)
        replace_file(plan.target, plan.old_bytes, plan.new_bytes)
    except (SafeWriteError, ValueError) as exc:
        raise PackError(str(exc).replace(str(plan.target), plan.label) + " sk8r did not modify the pack.") from exc
