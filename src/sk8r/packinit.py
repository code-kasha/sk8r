"""Explicit context-pack adoption, planned before approval and journalled."""

import argparse
import json
import os
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from sk8r.config import load_config, parse_config
from sk8r.git import GitError, find_root, run_git
from sk8r.hooks import template
from sk8r.journal import read, record
from sk8r.pack import PackSkip, build, find_block, gather_facts, plan_pack
from sk8r.paths import resolve_inside, validate_relative
from sk8r.safewrite import read_regular, replace_file
from sk8r.status import Snapshot, plan_facts
from sk8r.tomlwriter import toml_string


@dataclass(frozen=True)
class Write:
    """An immutable compare-before-write action."""

    path: Path
    old: bytes | None
    new: bytes
    executable: bool = False
    description: str = ""


def assignment(raw: bytes, section: str, key: str, value: str) -> bytes:
    """Insert an absent assignment, preserving all existing bytes."""
    text = raw.decode("utf-8")
    if key in tomllib.loads(text).get(section, {}):
        return raw
    newline = "\r\n" if b"\r\n" in raw else "\n"
    for header in re.finditer(r"^\[([^\]\r\n]+)\][ \t]*(?:#[^\r\n]*)?\r?$", text, re.MULTILINE):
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
    starts = list(re.finditer(rb"^" + re.escape(start) + rb"\r?$", raw, re.MULTILINE))
    ends = list(re.finditer(rb"^" + re.escape(end) + rb"\r?$", raw, re.MULTILINE))
    rendered = start + b"\n" + body + end
    if not starts and not ends:
        return raw + (b"\n" if raw and not raw.endswith(b"\n") else b"") + rendered + b"\n"
    if len(starts) != 1 or len(ends) != 1 or starts[0].end() >= ends[0].start():
        raise ValueError("Ambiguous adoption markers; repair them first. Nothing written.")
    return raw[: starts[0].start()] + rendered + raw[ends[0].end() :]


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
    for names in (tracked, [entry.name for entry in root.iterdir()]):
        matches = sorted(name for name in names if name.casefold() == "todo.md")
        if matches:
            return "TODO.md" if "TODO.md" in matches else matches[0]
    return "TODO.md"


def detect_records_branch(root: Path) -> str:
    """Prefer an existing main, otherwise use HEAD's branch, including unborn HEAD."""
    try:
        run_git(["show-ref", "--verify", "--quiet", "refs/heads/main"], root)
        return "main"
    except GitError:
        pass
    try:
        return run_git(["symbolic-ref", "--quiet", "--short", "HEAD"], root).strip()
    except GitError as exc:
        raise ValueError(
            "Cannot infer records_branch from detached HEAD; switch to a branch or set project.records_branch in sk8r.toml. Nothing written."
        ) from exc


def path_label(path: Path, root: Path) -> str:
    """Display external destinations absolutely; labels must never block adoption."""
    try:
        relative = Path(os.path.relpath(path, root))
        if ".." not in relative.parts:
            return relative.as_posix()
    except ValueError:
        pass
    return path.as_posix()


def plan_adoption(
    root: Path,
    *,
    plan: str | None = None,
    pack: str | None = None,
    hook: bool = False,
    remind: bool = False,
    config_bytes: bytes | None = None,
) -> tuple[list[Write], list[str]]:
    """Validate all destinations and compute adoption without writes."""
    writes: list[Write] = []
    notes: list[str] = []
    config_path = root / "sk8r.toml"
    old = read_regular(config_path) if config_bytes is None else config_bytes
    raw = old if old is not None else f"schema_version = 1\n\n[project]\nname = {toml_string(root.name)}\n".encode()
    data = tomllib.loads(raw.decode())
    project = data.get("project", {})
    chosen_plan = project.get("plan") or plan or detect_plan(root)
    chosen_pack = project.get("pack") or pack or "docs/context-pack.md"
    chosen_branch = project.get("records_branch") or detect_records_branch(root)
    for key, chosen in (("plan", chosen_plan), ("pack", chosen_pack), ("records_branch", chosen_branch)):
        if key in project:
            notes.append(f"Using configured {key}: {chosen}")
        raw = assignment(raw, "project", key, toml_string(chosen))
    plan_path = destination(root, chosen_plan)
    pack_path = destination(root, chosen_pack)
    existing_plan = read_regular(plan_path)
    if existing_plan is not None:
        existing_plan.decode("utf-8")
    if existing_plan is None:
        writes.append(
            Write(
                plan_path,
                None,
                b"# Task list\n\n## Phase 1: Getting started\n\n- [ ] Define the first task.\n- [ ] Review the result.\n",
            )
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
    config = parse_config(tomllib.loads(raw.decode()), source=config_path, root=root)
    writes.append(Write(config_path, old, raw))
    existing_pack = read_regular(pack_path)
    if existing_pack is not None:
        find_block(existing_pack, config.pack, chosen_pack)
    if existing_pack is None:
        content = (
            template("context-pack.md")
            .replace("{start_marker}", config.pack.start_marker)
            .replace("{end_marker}", config.pack.end_marker)
        )
        writes.append(Write(pack_path, None, content.encode()))
    agents = destination(root, "AGENTS.md")
    prior = read_regular(agents)
    body = f"Read `{chosen_pack}` and `{chosen_plan}` first. Check `git status` and recent commits.\nGit wins when sources disagree. Commit at task boundaries; after each commit,\nupdate the pack looking forward to the next task.\n".encode()
    writes.append(
        Write(agents, prior, block(prior or b"", b"<!-- sk8r:start-here -->", b"<!-- /sk8r:start-here -->", body))
    )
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
                    "Cannot safely edit this non-shell hook. Use `sk8r hook show` and manually integrate its stanza before the final exit; inspect core.hooksPath. Nothing written."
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
        if write.path == config_path:
            action = (
                f"Set plan = {toml_string(chosen_plan)}, pack = {toml_string(chosen_pack)} "
                f"and records_branch = {toml_string(chosen_branch)} "
                f"in {label} ({'create it' if write.old is None else 'keep other settings'})"
            )
        elif write.path == plan_path:
            action = f"Create {label} with starter tasks"
        elif write.path == pack_path:
            action = f"Create {label} from the template"
        elif write.path == agents:
            if write.old is None:
                action = f"Create {label} with the start-here block"
            elif b"<!-- sk8r:start-here -->" in write.old:
                action = f"Replace the start-here block in {label} (other content kept)"
            else:
                action = f"Append the start-here block to {label}"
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
            described.append(Write(write.path, write.old, write.new, write.executable, action))
    return described, notes


def _has_head(root: Path) -> bool:
    try:
        run_git(["rev-parse", "--verify", "HEAD"], root)
    except GitError:
        return False
    return True


def apply(root: Path, writes: list[Write]) -> list[str]:
    """Write approved changes and refresh without staging, recording each change."""
    results = []
    read(root)  # Validate reversal evidence before the first destination changes.
    for write in writes:
        if read_regular(write.path) != write.old:
            raise ValueError(f"{write.path} changed since preview; nothing written.")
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
    branch = (
        run_git(["rev-parse", "--abbrev-ref", "HEAD"], root).strip()
        if _has_head(root)
        else run_git(["symbolic-ref", "--quiet", "--short", "HEAD"], root).strip()
    )
    if branch != config.project.records_branch:
        return [*results, f"Refresh skipped: records branch is {config.project.records_branch!r}."]
    try:
        run_git(["rev-parse", "--verify", "HEAD"], root)
    except GitError:
        data = plan_facts((root / str(config.project.plan)).read_text(encoding="utf-8"), config)
        data["source"] = {
            "branch": branch,
            "kind": "working-tree",
            "label": f"working tree ({branch})",
            "plan": str(config.project.plan),
        }
        target = root / str(config.project.pack)
        prior = target.read_bytes()
        new, _, _ = build(prior, gather_facts(Snapshot(root, config, data)))
        if new != prior:
            replace_file(target, prior, new)
            record(root, target, "modified", prior, new, command="sk8r pack init")
        return [*results, f"Refreshed {config.project.pack}"]
    refresh = plan_pack(root)
    if isinstance(refresh, PackSkip):
        results.append(refresh.reason)
    else:
        if refresh.changed:
            replace_file(refresh.target, refresh.old_bytes, refresh.new_bytes)
            record(root, refresh.target, "modified", refresh.old_bytes, refresh.new_bytes, command="sk8r pack init")
        results.append(f"Refreshed {refresh.label}")
    return results


def command(args: argparse.Namespace) -> int:
    """Show one approval plan; noninteractive callers must explicitly consent."""
    root = find_root(args.project or Path.cwd())
    writes, notes = plan_adoption(root, plan=args.plan, pack=args.pack_path, hook=args.hook, remind=bool(args.remind))
    steps = [write.description for write in writes] + [
        "Refresh the pack's generated block on the records branch (never stage)"
    ]
    if args.json:
        print(json.dumps({"pack_init_version": 1, "plan": steps, "notes": notes}))
    else:
        print("\n".join(notes + [f"{i}. {step}" for i, step in enumerate(steps, 1)]))
    if args.dry_run:
        return 0
    if not args.yes:
        try:
            confirmed = sys.stdin.isatty() and input("Carry out this whole plan? [y/N] ").strip().lower() in (
                "y",
                "yes",
            )
        except EOFError:
            confirmed = False
        if not confirmed:
            print("sk8r: confirmation required; review the plan and use --yes.", file=sys.stderr)
            return 1
    results = apply(root, writes)
    print("\n".join(results), file=sys.stderr if args.json else sys.stdout)
    return 0
