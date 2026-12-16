"""`sk8r team init` and `sk8r team refresh`: the agreement and entry files (Step 4.5).

The agreement is a generated block in the agreement file (``AGENTS.md`` by default) between
``<!-- sk8r:agents:start -->`` and ``<!-- sk8r:agents:end -->``, rendered from a packaged
template and the registry. Configured entry files get a short block between
``<!-- sk8r:entry -->`` and ``<!-- /sk8r:entry -->`` pointing to it. Handwritten content
outside the markers is never touched, existing files are never overwritten, and `team init`
and `team refresh` journal every write for `sk8r undo`. The block holds no dates or commit hashes, so it changes
only when the registry or the records change.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from importlib.resources import files
from pathlib import Path, PurePosixPath

from sk8r.config import AgentsSettings, Config, ConfigError, load_config, parse_config
from sk8r.git import GitError, find_root, run_git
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
from sk8r.journal import check_writable, record, write_file
from sk8r.master import master_lines, named_master, without_master
from sk8r.packinit import (
    AGREEMENT_END,
    AGREEMENT_START,
    Write,
    assignment,
    block,
    destination,
    path_label,
    read_tables,
)
from sk8r.records import resolve_records_branch
from sk8r.safewrite import read_regular, replace_file
from sk8r.tomlwriter import toml_string

START = AGREEMENT_START
END = AGREEMENT_END
START_HERE = b"<!-- sk8r:start-here -->"
START_HERE_END = b"<!-- /sk8r:start-here -->"


def agreement_size_warning(agents: AgentsSettings, body: bytes) -> str | None:
    """Warn at a lower limit for instructions read at chat start."""
    entry_file = agents.agreement.name in {"AGENTS.md", "CLAUDE.md", "GEMINI.md"}
    limit = 4000 if entry_file or agents.agreement in agents.entry_files else 8000
    size = len(START) + len(END) + len(body) + 2
    if size > limit:
        return f"[agents-block-large]: the agreement block is {size} bytes (over {limit}); shorter roles help."
    return None


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _code(items: tuple[str, ...] | list[str]) -> str:
    return ", ".join(f"`{item}`" for item in items)


def render_agreement(config: Config, records_branch: str) -> bytes:
    """The block's body (without markers), ending with a newline."""
    agents = config.agents
    lead = agents.lead if agents else None
    found = config.teammate(lead) if lead else None
    if found:
        lead_line = f"**Lead:** {found[1].display_name} (`{lead}`) owns the records, plans, reviews and merges."
    else:
        lead_line = (
            "**Lead:** none yet. Tell your AI who should lead and review its change to `[agents] lead` in `sk8r.toml`."
        )
    active = [(k, m) for k, m in config.teammates.items() if m.active]
    former = [(k, m) for k, m in config.teammates.items() if not m.active]
    if active:
        rows = ["| Identifier | Teammate | Role | May create |", "|---|---|---|---|"]
        for key, mate in active:
            identifier = mate.identifier(key)
            may = (
                "anything except never-create (lead)"
                if identifier == lead
                else _code(mate.may_create) or "ask the lead"
            )
            rows.append(
                f"| `{identifier}` | {_cell(mate.display_name)} ({_cell(mate.maker)}) | {_cell(mate.role)} | {may} |"
            )
        table = "\n".join(rows)
    else:
        table = (
            "No teammates yet. Tell your lead AI who is on the team. Review the proposed `[teammates.<key>]` tables "
            "in `sk8r.toml` (`display_name`, `maker`, `model`) before the lead writes them."
        )
    if former:
        table += (
            "\n\nFormer teammates (kept for history): "
            + ", ".join(f"{m.display_name} (`{m.identifier(k)}`)" for k, m in former)
            + "."
        )
    values = {
        "lead_line": lead_line,
        "team_table": table,
        "records_branch": records_branch,
        "records": _code(config.records()),
        "never_create": f"Nobody commits {_code(agents.never_create)}."
        if agents and agents.never_create
        else "No `never_create` patterns are set.",
        "checks": _code(agents.checks) if agents and agents.checks else "none listed yet (`[agents] checks`)",
        "pulse_rule": (
            "- **Pulse:** run `sk8r pulse` at the start of a chat. The lead updates it with `sk8r pulse`\n"
            f"  on `{records_branch}` and commits any repair before starting a new step.\n"
            "  Leave the generated block to sk8r.\n"
        )
        if config.pulse
        else "",
    }
    text = files("sk8r").joinpath("templates", "agreement.md").read_text(encoding="utf-8")
    return re.sub(r"\{(\w+)\}", lambda m: values.get(m[1], m[0]), text).encode()


def entry_body(entry: PurePosixPath, agreement: PurePosixPath) -> bytes:
    """An entry file's block body: Claude Code imports the agreement; other tools get a pointer."""
    if entry.name == "CLAUDE.md":
        return f"@{import_path(entry, agreement)}\n\nThe team agreement and project rules are in `{agreement}` (imported above).\n".encode()
    return f"Read `{agreement}` first: it holds the team agreement and the project rules.\n".encode()


def place(raw: bytes, body: bytes) -> bytes:
    """Put the agreement block in ``raw``: replace it, or insert it after the start-here block, or append it."""
    check_markers(raw, START, END)
    here = block_span(raw, START_HERE, START_HERE_END)
    if here is None or marker_lines(raw, START, END) != ([], []):
        return block(raw, START, END, body)
    cut = raw.find(b"\n", here[1]) + 1 or len(raw)
    newline = line_end(raw)
    head = raw[:cut] + (b"" if raw[:cut].endswith(b"\n") else newline)
    return head + (b"\n" + START + b"\n" + body + END + b"\n").replace(b"\n", newline) + raw[cut:]


def current_block(raw: bytes) -> bytes | None:
    """The body between the agreement markers, or ``None`` when they are absent or ambiguous."""
    span = block_span(raw, START, END)
    return None if span is None else raw[raw.index(b"\n", span[0]) + 1 : span[1]].replace(b"\r\n", b"\n")


def _entry_files(root: Path, agents: AgentsSettings, *, claude_md: bool = False) -> tuple[PurePosixPath, ...]:
    entries = agents.entry_files
    claude = PurePosixPath("CLAUDE.md")
    claude_path = root / str(claude)
    implicit_claude = not agents.entry_files_explicit and claude != agents.agreement and claude_path.is_file()
    if claude not in entries and (claude_md or implicit_claude):
        entries += (claude,)
    return entries


def plan_init(root: Path, lead: str | None = None, *, claude_md: bool = False) -> tuple[list[Write], list[str], Config]:
    """Compute `team init`'s writes without writing; raise ``ValueError`` or ``ConfigError`` when refused."""
    config_path = root / "sk8r.toml"
    old = read_regular(config_path)
    if old is None:
        raise ValueError("No sk8r.toml yet; run `sk8r run` or `sk8r pack init` first. Nothing written.")
    raw = old
    data = read_tables(raw)
    notes: list[str] = []
    if "agents" not in data:
        raw = assignment(raw, "agents", "agreement", toml_string("AGENTS.md"))
    if lead is not None:
        if "lead" in data.get("agents", {}):
            notes.append(f"Keeping the configured lead: {data['agents']['lead']}")
        else:
            raw = assignment(raw, "agents", "lead", toml_string(lead))
    config = parse_config(tomllib.loads(raw.decode("utf-8")), source=config_path, root=root)
    agents = config.agents
    assert agents is not None  # added above when absent
    if not config.teammates:
        notes.append("No teammates yet: the agreement says how to add them; then run `sk8r team refresh`.")
    elif agents.lead is None:
        notes.append("No lead yet: pass --lead <identifier> or set [agents] lead; doctor warns until then.")
    records_branch = resolve_records_branch(root, config.project)
    writes: list[Write] = []
    if raw != old:
        writes.append(
            Write(config_path, old, raw, description=f"Add an [agents] table to {path_label(config_path, root)}")
        )
    target = destination(root, str(agents.agreement))
    prior = read_regular(target)
    agreement_body = render_agreement(config, records_branch)
    new = place(without_master(prior or b""), agreement_body)
    label = path_label(target, root)
    if prior is None:
        action = f"Create {label} with the team agreement block"
    elif current_block(prior) is not None:
        action = f"Replace the team agreement block in {label} (other content kept)"
    elif block_span(prior, START_HERE, START_HERE_END):
        action = f"Insert the team agreement block in {label} after the start-here block (other content kept)"
    else:
        action = f"Append the team agreement block to {label} (other content kept)"
    writes.append(Write(target, prior, new, description=action))
    for entry in _entry_files(root, agents, claude_md=claude_md):
        path = destination(root, str(entry))
        prior = read_regular(path)
        body = entry_body(entry, agents.agreement)
        new = block(prior or b"", ENTRY_START, ENTRY_END, body)
        label = path_label(path, root)
        if prior is None:
            action = f"Create {label} pointing to {agents.agreement}"
        elif entry_block(prior):
            action = f"Replace the sk8r entry block in {label} (other content kept)"
        else:
            action = f"Append a pointer to {agents.agreement} to {label} (other content kept)"
        writes.append(Write(path, prior, new, description=action))
    paths = [w.path for w in writes]
    if len(set(paths)) != len(paths):
        raise ValueError("The agreement and an entry file are the same file; choose distinct paths. Nothing written.")
    if warning := agreement_size_warning(agents, agreement_body):
        notes.append(f"Warning {warning}")
    writes = [w for w in writes if w.old != w.new]
    for write in writes:
        check_single_name(write.path)
    return writes, notes, config


def apply_init(root: Path, writes: list[Write]) -> list[str]:
    """Write the approved changes, journalling each for `sk8r undo`."""
    check_writable(root)
    for write in writes:
        if read_regular(write.path) != write.old:
            raise ValueError(f"{write.path} changed since the preview; nothing written.")
        check_single_name(write.path)
    results = []
    for write in writes:
        missing = []
        parent = write.path.parent
        while not parent.exists():
            missing.append(parent)
            parent = parent.parent
        for folder in reversed(missing):
            folder.mkdir()
            record(root, folder, "empty-dir-created", command="sk8r team init")
        replace_file(write.path, write.old, write.new)
        record(
            root,
            write.path,
            "created" if write.old is None else "modified",
            write.old,
            write.new,
            command="sk8r team init",
        )
        results.append(f"Wrote {path_label(write.path, root)}")
    return results


def init_command(args: argparse.Namespace) -> int:
    """``sk8r team init``: one plan, one approval, journalled writes."""
    try:
        root = find_root(args.project or Path.cwd())
        writes, notes, _ = plan_init(root, args.lead, claude_md=args.claude_md)
    except (GitError, ConfigError, OSError, ValueError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return 1
    steps = [w.description for w in writes]
    if args.json:
        print(json.dumps({"team_init_version": 1, "plan": steps, "notes": notes}, ensure_ascii=False))
    else:
        print("\n".join(notes + ([f"{i}. {s}" for i, s in enumerate(steps, 1)] or ["Nothing to change."])))
    if args.dry_run or not writes:
        return 0
    if not args.yes:
        confirmed = False
        if sys.stdin.isatty() and not args.json:
            try:
                confirmed = input("Carry out this plan? [y/N] ").strip().lower() in ("y", "yes")
            except EOFError:
                confirmed = False
        if not confirmed:
            print("sk8r: confirmation required; review the plan and use --yes. Nothing written.", file=sys.stderr)
            return 1
    try:
        results = apply_init(root, writes)
    except (OSError, ValueError) as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return 1
    print("\n".join([*results, "Undo with `sk8r undo`."]), file=sys.stderr if args.json else sys.stdout)
    return 0


def refresh_command(args: argparse.Namespace) -> int:
    """``sk8r team refresh [--check]``: regenerate the block on the records branch; exit 3 when stale with --check."""
    try:
        root = find_root(args.project or Path.cwd())
        config = load_config(root)
        records_branch = resolve_records_branch(root, config.project)
        branch = run_git(["rev-parse", "--abbrev-ref", "HEAD"], root).strip()
    except (GitError, ConfigError, OSError, ValueError) as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return 1
    if config.agents is None:
        print("sk8r: no [agents] table; run `sk8r team init` first.", file=sys.stderr)
        return 1
    if branch != records_branch:
        print(f"Skipped: the agreement is refreshed on {records_branch!r} only (this is {branch!r}).")
        return 0
    target = destination(root, str(config.agents.agreement))
    prior = read_regular(target)
    body = render_agreement(config, records_branch)
    if prior is None or current_block(prior) is None:
        print(f"sk8r: {config.agents.agreement} has no single agreement block; run `sk8r team init`.", file=sys.stderr)
        return 1
    if current_block(prior) == body:
        print(f"{config.agents.agreement} is already current.")
        return 0
    if args.check:
        print(f"sk8r: {config.agents.agreement}'s agreement block is stale; run `sk8r team refresh`.", file=sys.stderr)
        return 3
    try:
        check_single_name(target)
    except ValueError as exc:
        print(f"sk8r: {exc}", file=sys.stderr)
        return 1
    # Journalled too, so `sk8r undo` can step back through refreshes to before `team init`.
    write_file(root, target, prior, place(prior, body), command="sk8r team refresh")
    size = len(body)
    print(f"Updated {config.agents.agreement}: agreement block refreshed ({size} bytes). Not staged.")
    if warning := agreement_size_warning(config.agents, body):
        print(f"sk8r: warning {warning}", file=sys.stderr)
    return 0


def block_state(root: Path, config: Config) -> list[tuple[str, str]]:
    """Doctor's agreement findings as ``(code, message)``; only meaningful with ``[agents]``."""
    agents = config.agents
    if agents is None:
        return []
    found: list[tuple[str, str]] = []
    try:
        branch = run_git(["rev-parse", "--abbrev-ref", "HEAD"], root).strip()
        records_branch = resolve_records_branch(root, config.project)
    except (GitError, ValueError):
        return []
    if branch == records_branch:
        prior = read_regular(root / str(agents.agreement))
        current = current_block(prior) if prior is not None else None
        named = named_master(prior) if prior is not None else None
        if current is None and named is not None:  # `pack init` recorded the models without a team agreement
            if named != master_lines(config):
                found.append(("master-stale", f"{agents.agreement} names other models than sk8r.toml."))
        elif current is None:
            found.append(("agents-block-stale", f"{agents.agreement} has no agreement block."))
        elif current != render_agreement(config, records_branch):
            found.append(("agents-block-stale", f"{agents.agreement}'s agreement block differs from sk8r.toml."))
    for entry in _entry_files(root, agents):
        path = root / str(entry)
        if str(entry) == "CLAUDE.md" and path.is_symlink():
            continue  # sk8r never writes through links; `pack init` says what a linked CLAUDE.md needs
        prior = read_regular(path) or b""
        if entry_block(prior) is False:
            message = f"{entry} has an incomplete or repeated sk8r:entry block; remove the leftover marker lines first."
            found.append(("entry-file-missing", message))
            continue
        if entry.name == "CLAUDE.md":
            points = imports_file(prior, import_path(entry, agents.agreement))
        else:
            points = entry_block(prior)
        if not points:
            found.append(("entry-file-missing", f"{entry} does not point to {agents.agreement}."))
    return found
