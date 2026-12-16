"""Explicit context-pack adoption, planned before approval and journalled."""

import argparse
import json
import os
import re
import sys
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any

from sk8r import pulse
from sk8r.config import Config, load_config, parse_config
from sk8r.git import GitError, find_root, run_git
from sk8r.hooks import template
from sk8r.instructions import (
    ENTRY_END,
    ENTRY_START,
    block_span,
    check_markers,
    check_single_name,
    entry_block,
    import_path,
    imports_file,
    line_end,
    marker_lines,
)
from sk8r.journal import check_writable, record
from sk8r.master import COMMON, Model, ask_models, master_lines, parse_model_choices, teammate_tables
from sk8r.pack import PackSkip, build, find_block, gather_facts, plan_pack
from sk8r.paths import resolve_inside, validate_relative
from sk8r.plan import join_plans, parse_plan, pulse_lines
from sk8r.records import detect_records_branch, land_adoption, resolve_records_branch
from sk8r.safewrite import read_regular, replace_file
from sk8r.status import Snapshot, facts_of
from sk8r.tomlwriter import toml_string

AGREEMENT_START = b"<!-- sk8r:agents:start -->"
AGREEMENT_END = b"<!-- sk8r:agents:end -->"
_TABLES = ("project", "pack", "plan", "agents", "teammates", "run")
REFRESH_STEP = "Refresh the pack's generated block on the records branch (never stage)"
_FIRST_NEXT = (
    "Review the plan and decide what comes next.",
    "Ask the project owner to choose the next task.",
    "Decide which pending work to pick up.",
)


@dataclass(frozen=True)
class Write:
    """An immutable compare-before-write action."""

    path: Path
    old: bytes | None
    new: bytes
    executable: bool = False
    description: str = ""


@dataclass(frozen=True)
class AdoptionPlan:
    """The writes and notes to preview, plus whether this checkout can refresh the briefing."""

    writes: list[Write]
    notes: list[str]
    refresh: bool


def read_tables(raw: bytes) -> dict[str, Any]:
    """Parse ``sk8r.toml``; refuse a setting where adoption needs a table."""
    data = tomllib.loads(raw.decode("utf-8"))
    wrong = [name for name in _TABLES if not isinstance(data.get(name, {}), dict)]
    if wrong:
        raise ValueError(f"sk8r.toml: {wrong[0]} must be a table, such as [{wrong[0]}]. Nothing written.")
    return data


def _added(raw: bytes, expected: dict[str, Any], section: str) -> bytes:
    """``raw`` when it parses to ``expected``; an inline table or dotted keys cannot be extended as text."""
    try:
        same = tomllib.loads(raw.decode("utf-8")) == expected
    except tomllib.TOMLDecodeError:
        same = False
    if not same:
        raise ValueError(
            f"sk8r.toml writes {section} on one line or with dotted keys, and sk8r cannot add to that safely. "
            f"Write it as a [{section}] table with one setting per line, then run this again. Nothing written."
        )
    return raw


def assignment(raw: bytes, section: str, key: str, value: str) -> bytes:
    """Insert an absent assignment, preserving all existing bytes."""
    data = read_tables(raw)
    if key in data.get(section, {}):
        return raw
    data.setdefault(section, {})[key] = tomllib.loads(f"value = {value}")["value"]
    return _added(_insert(raw, section, key, value), data, section)


def _insert(raw: bytes, section: str, key: str, value: str) -> bytes:
    text = raw.decode("utf-8")
    newline = "\r\n" if b"\r\n" in raw else "\n"
    for header in re.finditer(r"^[ \t]*\[([^\[\]\r\n]+)\][ \t]*(?:#[^\r\n]*)?\r?$", text, re.MULTILINE):
        if header[1].strip().strip("\"'") == section:
            end = text.find("\n", header.end())
            end = len(text) if end < 0 else end + 1
            separator = "" if text[:end].endswith("\n") else newline
            return (text[:end] + separator + f"{key} = {value}{newline}" + text[end:]).encode()
    return (
        raw
        + ("" if text.endswith("\n") else newline).encode()
        + f"{newline}[{section}]{newline}{key} = {value}{newline}".encode()
    )


def block(raw: bytes, start: bytes, end: bytes, body: bytes) -> bytes:
    """Replace one whole-line owned block or append it; reject ambiguity."""
    check_markers(raw, start, end)
    starts, ends = marker_lines(raw, start, end)
    newline = line_end(raw)
    rendered = (start + b"\n" + body + end).replace(b"\n", newline)
    if not starts and not ends:
        new = raw + (newline if raw and not raw.endswith(b"\n") else b"") + rendered + newline
        if block_span(new, start, end) is None:
            raise ValueError(
                f"The file for {start.decode()} has a code block or comment that is never closed, or whose end is not "
                "clear, so a block added after it could be part of it. Close it, then run this again. Nothing written."
            )
        return new
    span = block_span(raw, start, end)
    if span is None:
        raise ValueError(
            f"Ambiguous adoption markers: {start.decode()} and {end.decode()} must each be there once, in this order. "
            "Remove the leftover line, then run this again. Nothing written."
        )
    return raw[: span[0]] + rendered + raw[span[1] + len(end) :]


def destination(root: Path, label: str) -> Path:
    """Resolve a file destination while refusing linked parents and special files."""
    relative = validate_relative(label)
    target = root.joinpath(*relative.parts)
    for path in (target, *target.parents):
        if path == root:
            break
        if path.is_symlink() or (path.exists() and getattr(path.lstat(), "st_file_attributes", 0) & 0x400):
            raise ValueError(f"{path} is a link; nothing written.")
    resolve_inside(root, relative)
    return target


def detect_plan(root: Path) -> str:
    """Find the exact task-list spelling, preferring the Git index."""
    tracked = run_git(["ls-files", "-z"], root).split("\0")
    candidates = ("TODO.md", "todo.md", "plan/todo.md", "plan/TODO.md", "docs/todo.md", "docs/TODO.md")
    for names in (
        tracked,
        [
            p.relative_to(root).as_posix()
            for folder in (root, root / "plan", root / "docs")
            if folder.is_dir()
            for p in folder.iterdir()
            if p.is_file()
        ],
    ):
        for name in candidates:
            if name in names:
                return name
    return "TODO.md"


def detect_log(root: Path) -> str:
    """Find an existing log's exact spelling for a general project; default ``log.md``."""
    tracked = set(run_git(["ls-files", "-z"], root).split("\0"))
    present = {  # exact spellings: a case-insensitive file system would also find "LOG.md" as "log.md"
        p.relative_to(root).as_posix()
        for folder in (root, root / "docs")
        if folder.is_dir()
        for p in folder.iterdir()
        if p.is_file()
    }
    for names in (tracked, present):
        for name in ("log.md", "LOG.md", "docs/log.md"):
            if name in names:
                return name
    return "log.md"


GENERAL_PLAN = (
    b"# Plan\n\n## Phase 1: Getting started\n\n"
    b"- [ ] Describe the project, where its things live and its current state in the briefing.\n"
)
GENERAL_NEXT = b"- [ ] Write down the next thing to do and what will count as done.\n"
GENERAL_BACKUP = b"- [ ] Back up what is there now, check the backup is complete, and record it in the log.\n"


# Asked to "save what we decided", a model may write to a memory of its own, which no other model can read (Step 11.8).
KEEP_HERE = (
    "When asked to save or remember something about this project, write it into these files,\n"
    "not into a memory of your own: other chats and models can read only these files.\n"
)


def general_log(today: str) -> bytes:
    """A starter log: dated entries, newest last."""
    return (
        "# Log\n\nDated entries, newest last: what was done, decided or found, and where the evidence is.\n\n"
        f"## 1. {today} \u2014 Started\n\n"
        "Adopted sk8r's light setup: the briefing, the plan and this log.\n"
    ).encode()


def path_label(path: Path, root: Path) -> str:
    """Display external destinations absolutely; labels must never block adoption."""
    try:
        relative = Path(os.path.relpath(path, root))
        if ".." not in relative.parts:
            return relative.as_posix()
    except ValueError:
        pass
    return path.as_posix()


def claude_entry(root: Path, config: Config, notes: list[str], *, claude_md: bool = False) -> Write | None:
    """The ``CLAUDE.md`` pointer: Claude Code skips ``AGENTS.md`` when any ``CLAUDE.md`` exists (D54)."""
    entry = PurePosixPath("CLAUDE.md")
    agents = config.agents
    if agents is not None and agents.agreement == entry:
        return None
    path = root / str(entry)
    configured = agents is not None and entry in agents.entry_files
    implicit = (agents is None or not agents.entry_files_explicit) and (path.exists() or path.is_symlink())
    if not (claude_md or configured or implicit):
        return None
    if path.is_symlink():
        try:
            same = path.samefile(root / "AGENTS.md")
        except OSError:
            same = False
        if not same:
            notes.append("CLAUDE.md is a link; left alone. Add a line @AGENTS.md to its target so Claude reads it.")
        return None
    prior = read_regular(destination(root, "CLAUDE.md"))
    if prior is not None and imports_file(prior, "AGENTS.md"):
        return None
    elsewhere = import_path(PurePosixPath("CLAUDE.md"), config.agents.agreement) if config.agents else None
    if prior is not None and elsewhere and entry_block(prior) and imports_file(prior, elsewhere):
        return None  # `sk8r team init` points it to an agreement elsewhere
    body = b"@AGENTS.md\n\nThis project's instructions are in `AGENTS.md` (imported above).\n"
    action = "Create CLAUDE.md, which" if prior is None else "Append a block to CLAUDE.md (other content kept) that"
    if prior is not None and entry_block(prior):
        action = "Replace the sk8r entry block in CLAUDE.md (other content kept) with one that"
    new = block(prior or b"", ENTRY_START, ENTRY_END, body)
    return Write(
        path,
        prior,
        new,
        description=f"{action} imports AGENTS.md for Claude",
    )


def add_models(
    raw: bytes, master: Model | None, others: list[Model], notes: list[str], master_hint: str
) -> tuple[bytes, list[str]]:
    """Add the chosen models to ``sk8r.toml``'s bytes; a configured master is kept."""
    data = read_tables(raw)
    lead = data.get("agents", {}).get("lead")
    if lead is not None and master is not None and master.identifier != lead:
        notes.append(
            f"Keeping the configured master: {lead}. To change it, tell your AI who should lead and review its "
            "proposed update to [agents] lead in sk8r.toml. After approval, it can write the change and rerun."
        )
        master = None
    if lead is None and master is None:
        if others:
            raise ValueError("--model adds other models; choose the one master with --master. Nothing written.")
        common = ", ".join(item.identifier for item in COMMON)
        notes.append(
            f"No master model chosen; set one with {master_hint} NAME (common: {common}; other names work too). In a chat, ask the user."
        )
        return raw, []
    actions = []
    if lead is None and master is not None:
        raw = assignment(raw, "agents", "lead", toml_string(master.identifier))
        actions.append(f"master {master.name} ({master.identifier})")
    tables = teammate_tables(data, master, others)
    if tables:
        newline = "\r\n" if b"\r\n" in raw else "\n"
        tables = tables if raw.endswith(b"\n") else "\n" + tables
        new = tomllib.loads(tables)["teammates"]
        expected = read_tables(raw)
        expected.setdefault("teammates", {}).update(new)
        raw = _added(raw + tables.replace("\n", newline).encode(), expected, "teammates")
        added = [m["model"] for m in new.values()]
        extra = [name for name in added if master is None or name != master.identifier]
        if extra:
            actions.append("other models " + ", ".join(extra))
    return raw, actions


def refreshed_agreement(root: Path, config: Config, agents: Path, agents_bytes: bytes) -> Write | None:
    """The team agreement brought up to date with ``config``, or ``None`` without one or when it is current.

    ``agents_bytes`` is what this adoption writes to ``agents`` (``AGENTS.md``), which usually holds the agreement.
    """
    from sk8r.agreement import current_block, place, render_agreement  # it imports this module

    if config.agents is None:
        return None
    path = destination(root, str(config.agents.agreement))
    prior = agents_bytes if path == agents else read_regular(path)
    body = render_agreement(config, resolve_records_branch(root, config.project))
    if prior is None or current_block(prior) in (None, body):
        return None
    return Write(path, prior, place(prior, body))


def _adoption_plan_files(root: Path, config: Config, text: str) -> list[tuple[str, str]]:
    files = [(str(config.project.plan), text)]
    files.extend(
        (str(path), resolve_inside(root, path).read_bytes().decode("utf-8")) for path in config.project.extra_plans
    )
    return files


def _initial_pulse(root: Path, config: Config, text: str, records: str) -> tuple[bytes, str]:
    assert config.pulse
    files = _adoption_plan_files(root, config, text)
    topics = [(path, parse_plan(body, config)) for path, body in files[1:]]
    for next_text in _FIRST_NEXT:
        seeded = pulse.seed_section(text, config.pulse, next_text)
        plan = join_plans([(files[0][0], parse_plan(seeded, config)), *topics])
        found = pulse.judge(root, config, plan, seeded, records)
        if found is None or found.state == "flatlined":
            continue
        if found.state == "skipped":
            snapshot = Snapshot(root, config, {"source": {"branch": records}}, seeded, plan)
            seeded = pulse.revived_snapshot(snapshot, found)
        return seeded.encode("utf-8"), next_text
    raise ValueError("Cannot choose a starter Next line that avoids finished tasks. Use pack init --no-pulse.")


def plan_adoption(
    root: Path,
    *,
    plan: str | None = None,
    pack: str | None = None,
    hook: bool = False,
    remind: bool = False,
    config_bytes: bytes | None = None,
    general: bool = False,
    log: str | None = None,
    master: Model | None = None,
    others: list[Model] | None = None,
    master_hint: str = "--master",
    offer_pulse: bool = False,
    claude_md: bool = False,
) -> AdoptionPlan:
    """Validate all destinations and compute adoption without writes.

    ``general`` adopts the light setup for a project that is not code (Phase 8): general
    templates, a starter log, and ``kind = "general"`` with ``log`` in ``[project]``.
    ``master`` and ``others`` are recorded as ``[agents] lead`` and ``[teammates]`` (Step 8.9).
    """
    writes: list[Write] = []
    notes: list[str] = []
    config_path = root / "sk8r.toml"
    old = read_regular(config_path) if config_bytes is None else config_bytes
    raw = old if old is not None else f"schema_version = 1\n\n[project]\nname = {toml_string(root.name)}\n".encode()
    data = read_tables(raw)
    project = data.get("project", {})
    configured_plan = project.get("plan")
    plan_root = next(iter(configured_plan), None) if isinstance(configured_plan, list) else configured_plan
    if configured_plan is not None and (not isinstance(plan_root, str) or not plan_root):
        raise ValueError("sk8r.toml: project.plan must name a plan file or a non-empty list of plan files.")
    chosen_plan = plan_root if isinstance(plan_root, str) else plan or detect_plan(root)
    chosen_pack = project.get("pack") or pack or "docs/context-pack.md"
    chosen_branch = project.get("records_branch") or detect_records_branch(root)
    for key, chosen in (("plan", chosen_plan), ("pack", chosen_pack), ("records_branch", chosen_branch)):
        if key in project:
            notes.append(f"Using configured {key}: {chosen}")
        raw = assignment(raw, "project", key, toml_string(chosen))
    chosen_log = None
    if general:
        if project.get("kind", "general") != "general":
            raise ValueError(
                f"sk8r.toml says kind = {toml_string(str(project['kind']))}; a general adoption needs "
                'kind = "general" or no kind. Nothing written.'
            )
        if data.get("run"):
            raise ValueError(
                "sk8r.toml has run profiles; a general project has none. Remove them, or adopt "
                "without --general. Nothing written."
            )
        chosen_log = project.get("log") or log or detect_log(root)
        for key, chosen in (("kind", "general"), ("log", chosen_log)):
            if key in project:
                notes.append(f"Using configured {key}: {chosen}")
            raw = assignment(raw, "project", key, toml_string(chosen))
    elif log is not None:
        raise ValueError("--log applies only with --general. Nothing written.")
    plan_path = destination(root, chosen_plan)
    pack_path = destination(root, chosen_pack)
    existing_plan = read_regular(plan_path)
    plan_text = existing_plan
    if existing_plan is None:
        plan_text = (
            GENERAL_PLAN + (GENERAL_BACKUP if data.get("folders") else GENERAL_NEXT)
            if general
            else b"# Task list\n\n## Phase 1: Getting started\n\n- [ ] Define the first task.\n- [ ] Review the result.\n"
        )
        prefixes = data.get("pack", {}).get("phase_prefixes")
        if prefixes is not None and not any("Phase 1: Getting started".startswith(prefix) for prefix in prefixes):
            text = raw.decode()
            section = re.search(r"(?ms)^\[pack\][^\n]*\n(.*?)(?=^\[|\Z)", text)
            if section is None:
                raise ValueError("Cannot safely edit inline pack.phase_prefixes; use a [pack] table first.")
            body = re.sub(r"(?ms)^([ \t]*phase_prefixes[ \t]*=[ \t]*)\[.*?\]", r'\g<1>["Phase "]', section[1], count=1)
            raw = (text[: section.start(1)] + body + text[section.end(1) :]).encode()
        raw = assignment(raw, "pack", "phase_prefixes", '["Phase "]')
    raw, chosen_models = add_models(raw, master, others or [], notes, master_hint)
    assert plan_text is not None
    added_setting = False
    if offer_pulse and "pulse" not in data.get("plan", {}):
        if pulse_lines(plan_text.decode("utf-8"), "Pulse"):
            notes.append(
                f"Kept the existing ## Pulse in {chosen_plan}. Choose a different [plan] pulse heading to enable it."
            )
        else:
            raw = assignment(raw, "plan", "pulse", '"Pulse"')
            added_setting = True
    config = parse_config(tomllib.loads(raw.decode()), source=config_path, root=root)
    starter_next = None
    if offer_pulse and config.pulse and not pulse_lines(plan_text.decode("utf-8"), config.pulse):
        plan_text, starter_next = _initial_pulse(root, config, plan_text.decode("utf-8"), chosen_branch)
    if plan_text != existing_plan:
        writes.append(Write(plan_path, existing_plan, plan_text))
    branch = _checkout_branch(root)
    refresh = branch == chosen_branch
    if not refresh:
        checkout = f"branch {branch!r}" if branch else "a detached HEAD"
        notes.append(
            f"Warning: You are on {checkout}. sk8r status and sk8r pack read sk8r.toml and the plan from "
            f"records branch {chosen_branch!r}. "
            f"{land_adoption(chosen_branch)} Then run sk8r pack on {chosen_branch!r} to refresh the briefing."
        )
    if existing_plan is not None:
        notes.extend(
            f"Warning: {warning.code} ({chosen_plan}:{warning.line}): {warning.message}"
            for warning in parse_plan(plan_text.decode("utf-8"), config).warnings
            if warning.code == "uncounted-tasks"
        )
    writes.append(Write(config_path, old, raw))
    existing_pack = read_regular(pack_path)
    if existing_pack is not None:
        find_block(existing_pack, config.pack, chosen_pack)
    if existing_pack is None:
        content = (
            template("context-pack-general.md" if general else "context-pack.md")
            .replace("{start_marker}", config.pack.start_marker)
            .replace("{end_marker}", config.pack.end_marker)
        )
        writes.append(Write(pack_path, None, content.encode()))
    log_path = None
    if chosen_log is not None:
        log_path = destination(root, chosen_log)
        existing_log = read_regular(log_path)
        if existing_log is not None:
            existing_log.decode("utf-8")
        else:
            writes.append(Write(log_path, None, general_log(date.today().isoformat())))
    agents = destination(root, "AGENTS.md")
    prior = read_regular(agents)
    team_records = "Follow the team agreement for record updates and wrap-up.\n"
    body = (
        f"Read `{chosen_pack}` and `{chosen_plan}` first. Check `git status` and recent commits.\n"
        "Git wins when sources disagree. Commit at task boundaries.\n"
        + (
            team_records
            if config.agents is not None
            else "After each commit, update the pack looking forward to the next task.\n"
        )
        + KEEP_HERE
    ).encode()
    if chosen_log is not None:
        body = (
            f"Read `{chosen_pack}`, `{chosen_plan}` and the latest entries of `{chosen_log}` first.\n"
            "Before changing anything outside this folder (settings, saves, installed files), back up\n"
            "what is there now and check the backup is complete; an incomplete backup is no backup.\n"
            "With folders declared in sk8r.toml, change none of them until `sk8r checkpoint guard` passes.\n"
            + (
                team_records
                if config.agents is not None
                else f"Record what you did, decided or found in `{chosen_log}`, and update the pack's current\n"
                "state and next step. Commit these records at task boundaries.\n"
            )
            + KEEP_HERE
        ).encode()
    body += (
        b"In a work or client repo, check the team's rules. Until the team agrees, never stage, commit or merge "
        b"sk8r's files or edit an existing `AGENTS.md` or `CLAUDE.md` for sk8r.\n"
    )
    if not marker_lines(prior or b"", AGREEMENT_START, AGREEMENT_END)[
        0
    ]:  # a team agreement already names the lead and the team
        body += master_lines(config)
    new_agents = block(prior or b"", b"<!-- sk8r:start-here -->", b"<!-- /sk8r:start-here -->", body)
    agreement = refreshed_agreement(root, config, agents, new_agents)
    if agreement is not None and agreement.path == agents:
        new_agents = agreement.new
    writes.append(Write(agents, prior, new_agents))
    if agreement is not None and agreement.path != agents:
        writes.append(agreement)
    entry = claude_entry(root, config, notes, claude_md=claude_md)
    if entry is not None:
        writes.append(entry)
    if hook:
        folder = Path(run_git(["rev-parse", "--git-path", "hooks"], root).strip())
        target = (root / folder / "pre-commit").absolute()
        prior = read_regular(target)
        wrapper = template("pre-commit.sh").encode()
        stanza = (
            b"# >>> sk8r pack hook\n" + wrapper.split(b"\n", 1)[1].rsplit(b"exit 0", 1)[0] + b"# <<< sk8r pack hook\n"
        )
        if prior is None:
            new = b"#!/bin/sh\n" + stanza + b"exit 0\n"
        else:
            if (
                not re.match(rb"#![^\n]*(?:/|\s)(?:sh|bash|dash)(?:\s|\r?\n)", prior)
                or b"\0" in prior
                or any(marker in prior for marker in (b"hook id:", b"husky", b"pre_commit", b"lefthook"))
                or b"\r" in prior
            ):
                raise ValueError(
                    "Cannot safely edit this non-shell hook. Ask your AI to inspect core.hooksPath and use "
                    "`sk8r hook show` to propose how to integrate its stanza before the final exit. "
                    "Review the proposal before it writes. Nothing written."
                )
            if b"# >>> sk8r pack hook" in prior or b"# <<< sk8r pack hook" in prior:
                new = block(
                    prior,
                    b"# >>> sk8r pack hook",
                    b"# <<< sk8r pack hook",
                    stanza.split(b"\n", 1)[1].rsplit(b"# <<<", 1)[0],
                )
            else:
                exits = list(re.finditer(rb"^exit(?:[ \t]+[^\n]*)?$", prior, re.MULTILINE))
                offset = exits[-1].start() if exits else len(prior)
                new = (
                    prior[:offset]
                    + (b"\n" if offset and prior[offset - 1 : offset] != b"\n" else b"")
                    + stanza
                    + prior[offset:]
                )
        writes.append(Write(target, prior, new, prior is None))
    if remind:
        target = destination(root, ".claude/settings.json")
        prior = read_regular(target)
        settings = json.loads(prior or b"{}")
        reminder = json.loads(template("claude-settings.json"))
        if not isinstance(settings, dict) or not isinstance(settings.get("hooks", {}), dict):
            raise ValueError("Claude settings and hooks must be objects. Nothing written.")
        hooks = settings.setdefault("hooks", {})
        for event, entries in reminder["hooks"].items():
            existing = hooks.setdefault(event, [])
            if not isinstance(existing, list):
                raise TypeError("Invalid Claude hook event list. Nothing written.")
            for entry in entries:
                if entry not in existing:
                    existing.append(entry)
        writes.append(Write(target, prior, (json.dumps(settings, indent=2) + "\n").encode()))
    paths = [write.path for write in writes]
    if len(set(paths)) != len(paths):
        raise ValueError("Adoption destinations overlap; choose distinct paths. Nothing written.")
    described = []
    for write in writes:
        label = path_label(write.path, root)
        if write is entry:
            action = write.description
        elif agreement is not None and write is agreement:
            action = f"Update the team agreement in {label} to match sk8r.toml (other content kept)"
        elif write.path == config_path:
            general_keys = f', kind = "general", log = {toml_string(chosen_log)}' if chosen_log is not None else ""
            plan_setting = (
                "Keep the configured plan list and set"
                if isinstance(configured_plan, list)
                else f"Set plan = {toml_string(chosen_plan)},"
            )
            action = (
                f"{plan_setting} pack = {toml_string(chosen_pack)}{general_keys} "
                f"and records_branch = {toml_string(chosen_branch)} "
                f"in {label} ({'create it' if write.old is None else 'keep other settings'})"
            )
            if chosen_models:
                action += "; record " + " and ".join(chosen_models)
            if added_setting:
                action += '. Set [plan] pulse = "Pulse"'
        elif write.path == log_path:
            action = f"Create {label}, the project's dated log, with its first entry"
        elif write.path == plan_path:
            action = f"Create {label} with starter tasks" if write.old is None else f"Add the Pulse to {label}"
            if starter_next:
                action += f'. Set Next to "{starter_next}"'
        elif write.path == pack_path:
            action = f"Create {label} from the {'general ' if general else ''}template"
        elif write.path == agents:
            if write.old is None:
                action = f"Create {label} with the start-here block"
            elif b"<!-- sk8r:start-here -->" in write.old:
                action = f"Replace the start-here block in {label} (other content kept)"
            else:
                action = f"Append the start-here block to {label}"
            if agreement is not None and agreement.path == agents:
                action += ", and update its team agreement to match sk8r.toml"
        elif write.path.name == "pre-commit":
            if write.old is None:
                action = f"Create the pre-commit hook ({label}) with the sk8r stanza"
            elif b"# >>> sk8r pack hook" in write.old:
                action = f"Replace the sk8r block in the pre-commit hook ({label})"
            else:
                suffix = (
                    ", before its final exit" if re.search(rb"^exit(?:[ \t]+[^\n]*)?$", write.old, re.MULTILINE) else ""
                )
                action = f"Insert the sk8r stanza into the existing pre-commit hook ({label}){suffix}"
        else:
            action = (
                f"Create {label} with the commit reminder"
                if write.old is None
                else f"Merge the commit reminder into {label} (other settings kept)"
            )
        if write.old != write.new:
            check_single_name(write.path)
            described.append(Write(write.path, write.old, write.new, write.executable, action))
    return AdoptionPlan(described, notes, refresh)


def _checkout_branch(root: Path) -> str | None:
    """Return the checkout branch, including before its first commit, or None for detached HEAD."""
    try:
        return run_git(["symbolic-ref", "--quiet", "HEAD"], root).strip().removeprefix("refs/heads/")
    except GitError:
        run_git(["rev-parse", "--verify", "HEAD"], root)
        return None


def _refresh(root: Path, target: Path, old: bytes, new: bytes, label: str) -> str:
    """Write the refreshed pack. A hard-linked one is left alone: only now is it known whether it must change."""
    if new == old:
        return f"Refreshed {label}"
    if target.lstat().st_nlink > 1:
        return (
            f"Refresh skipped: {label} is out of date, and it is hard-linked: the same file also has another name, and sk8r would "
            "separate the two. Replace it with its own copy, then run `sk8r pack`."
        )
    replace_file(target, old, new)
    record(root, target, "modified", old, new, command="sk8r pack init")
    return f"Refreshed {label}"


def apply(root: Path, writes: list[Write]) -> list[str]:
    """Write approved changes and refresh without staging, recording each change."""
    results = []
    check_writable(root)
    for write in writes:
        if read_regular(write.path) != write.old:
            raise ValueError(f"{write.path} changed since preview; nothing written.")
        check_single_name(write.path)
    for write in writes:
        missing = []
        parent = write.path.parent
        while not parent.exists():
            missing.append(parent)
            parent = parent.parent
        for folder in reversed(missing):
            folder.mkdir()
            record(root, folder, "empty-dir-created", command="sk8r pack init")
        replace_file(write.path, write.old, write.new)
        record(
            root,
            write.path,
            "created" if write.old is None else "modified",
            write.old,
            write.new,
            command="sk8r pack init",
        )
        if write.executable and os.name != "nt":
            write.path.chmod(write.path.stat().st_mode | 0o111)
        results.append(f"Wrote {write.path}")
    config = load_config(root)
    records = resolve_records_branch(root, config.project)
    if _checkout_branch(root) != records:
        return [*results, land_adoption(records)]
    try:
        run_git(["rev-parse", "--verify", "HEAD"], root)
    except GitError:
        text = (root / str(config.project.plan)).read_bytes().decode("utf-8")
        plan = join_plans([(path, parse_plan(body, config)) for path, body in _adoption_plan_files(root, config, text)])
        data = facts_of(plan, config)
        data["source"] = {
            "branch": records,
            "kind": "working-tree",
            "label": f"working tree ({records})",
            "plan": str(config.project.plan),
        }
        target = root / str(config.project.pack)
        prior = target.read_bytes()
        new, _, _ = build(prior, gather_facts(Snapshot(root, config, data, text, plan)))
        return [*results, _refresh(root, target, prior, new, str(config.project.pack))]
    refresh = plan_pack(root)
    if isinstance(refresh, PackSkip):
        results.append(refresh.reason)
    else:
        results.append(_refresh(root, refresh.target, refresh.old_bytes, refresh.new_bytes, refresh.label))
    return results


def command(args: argparse.Namespace) -> int:
    """Show one approval plan; noninteractive callers must explicitly consent."""
    root = find_root(args.project or Path.cwd())
    existing = read_regular(root / "sk8r.toml")
    data = read_tables(existing) if existing is not None else {}
    # A rerun in a general project keeps its kind of instructions without repeating --general.
    general = bool(args.general) or data.get("project", {}).get("kind") == "general"
    master, others = parse_model_choices(args.master, args.model)
    interactive = sys.stdin.isatty() and not (args.yes or args.dry_run or args.json)
    if interactive and (master is None or not others) and data.get("agents", {}).get("lead") is None:
        try:
            master, others = ask_models(input, print, master, others)
        except EOFError:
            print("sk8r: no answer; nothing written.", file=sys.stderr)
            return 1
    adoption = plan_adoption(
        root,
        plan=args.plan,
        pack=args.pack_path,
        hook=args.hook,
        remind=bool(args.remind),
        general=general,
        log=args.log,
        master=master,
        others=others,
        offer_pulse=not args.no_pulse,
        claude_md=args.claude_md,
    )
    steps = [write.description for write in adoption.writes]
    if adoption.refresh:
        steps.append(REFRESH_STEP)
    if args.json:
        print(
            json.dumps(
                {
                    "pack_init_version": 1,
                    "kind": "general" if general else "code",
                    "plan": steps,
                    "notes": adoption.notes,
                }
            )
        )
    else:
        print("\n".join(adoption.notes + [f"{i}. {step}" for i, step in enumerate(steps, 1)]))
    if args.dry_run:
        return 0
    if not args.yes:
        try:
            confirmed = interactive and input("Carry out this whole plan? [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            confirmed = False
        if not confirmed:
            print("sk8r: confirmation required; review the plan and use --yes.", file=sys.stderr)
            return 1
    results = apply(root, adoption.writes)
    print("\n".join(results), file=sys.stderr if args.json else sys.stdout)
    return 0
