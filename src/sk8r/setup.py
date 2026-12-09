"""Explicitly confirmed setup execution; no other command executes setup entries.

The complete plan is printed before prompting or executing. Commands inherit
stdio and run sequentially without a shell. Paths are rechecked before each
command so an earlier command cannot redirect a later working directory outside
the repository through a symlink.
"""

import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import PureWindowsPath
from typing import IO, Any

from sk8r.config import Config
from sk8r.django_db import GUARDED_MIGRATE, local_database
from sk8r.doctor import Report, profile_findings, resolve_program
from sk8r.journal import check_writable, directory_fingerprint, safe_directory
from sk8r.journal import record as journal_record
from sk8r.paths import resolve_inside
from sk8r.programs import program_name, python_program_name
from sk8r.safewrite import read_regular
from sk8r.setup_records import check_record_paths, needed, record, record_path
from sk8r.start import build_plan, describe_program

_USER_MODULE_INSTALL = re.compile(
    r"""\s*(?:[\w.]+\\)?Install-(?:PSResource|Module)\s+[^\r\n;|]*?(?<!\S)-Scope(?:\s+|:)"""
    r"""(?:CurrentUser|'CurrentUser'|"CurrentUser")(?=$|[\s;|])""",
    re.IGNORECASE,
)


def setup_command_note(command: Sequence[str]) -> str | None:
    """Describe recognized setup side effects that sk8r undo leaves in place."""
    program = PureWindowsPath(command[0]).name.casefold().removesuffix(".exe")
    if program not in ("pwsh", "powershell"):
        return None
    for index, arg in enumerate(command[1:], 1):
        option = arg.casefold()
        if option in ("-file", "-f", "-encodedcommand", "-enc", "-e"):
            break
        if option in ("-command", "-c"):
            if _USER_MODULE_INSTALL.match(" ".join(command[index + 1 :])):
                return "Installs PowerShell modules for your user account. sk8r undo leaves them installed."
            break
    return None


def describe_env_step(root: Any, env: dict[str, Any], target: Any, raw: bytes | None, keys: list[str]) -> str:
    """The app-settings step in words: which file, created or changed, which key names (G5)."""
    from sk8r.appenv import summarize_keys

    name = target.relative_to(root).as_posix()
    example = env.get("example", ".env.example")
    if not keys:
        if not (root / example).is_file() and not env.get("required"):
            return f"App settings: nothing to add; there is no {example} saying which keys the app reads."
        return f"App settings: nothing to add to {name}."
    source = f"keys listed in {example}" if (root / example).is_file() else "keys marked required"
    action = "create" if raw is None else "add to"
    return f"App settings: {action} {name}: {summarize_keys(keys)} ({source}; names only)."


def check_setup_paths(config: Config, profile: str) -> None:
    """Check every setup destination before trust, setup commands or earlier entries can make changes."""
    selected = config.run.get(profile)
    if selected and (selected.setup or selected.env is not None):
        check_writable(config.source.parent)
        check_record_paths(config, profile)


def setup_profile(
    config: Config, profile: str, *, dry_run: bool = False, yes: bool = False, command_output: IO[Any] | None = None
) -> int:
    """Print setup, obtain confirmation, execute in order and report profile readiness."""
    build_plan(config, profile)
    entries = config.run[profile].setup
    env = config.run[profile].env
    if not entries and env is None:
        print(f"Profile {profile!r} has no setup entries.")
        return 0
    root = config.source.parent
    pending = [
        (index, entry)
        for index, entry in enumerate(entries)
        if entry.sqlite_database is None or needed(root, profile, index, entry)
    ]
    pending.sort(key=lambda item: item[1].sqlite_database is not None)
    planned_commands = {
        index: tuple((python_program_name(c[0]), *c[1:]) for c in entry.commands) for index, entry in pending
    }
    print(f"setup profile: {profile}")
    for index, entry in pending:
        folder = resolve_inside(root, entry.dir)
        print(f"setup: {entry.description}")
        print(f"  dir: {entry.dir}\n  folder: {folder}")
        if entry.sqlite_database is not None:
            print(f"  guarded SQLite file: {entry.sqlite_database}")
        for command in planned_commands[index]:
            program = program_name(folder, command[0])
            print(f"  command: {json.dumps((program, *command[1:]))}")
            if note := setup_command_note(command):
                print(f"    {note}")
            print(f"    program: {describe_program(root, folder, program)}")
    if env is not None:
        from sk8r.appenv import describe_missing, inspect

        target, raw, missing, keys = inspect(root, env)
        print(describe_env_step(root, env, target, raw, keys))
        describe_missing(missing, env)
    sys.stdout.flush()
    if dry_run:
        print("Dry run: nothing executed.")
        return 0
    if not yes:
        if not sys.stdin.isatty():
            print("sk8r: confirmation required; review the plan and use --yes.", file=sys.stderr)
            return 1
        try:
            confirmed = input("Run setup? [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            confirmed = False
        if not confirmed:
            print("Setup cancelled; confirmation required.", file=sys.stderr)
            return 1
    check_setup_paths(config, profile)
    failed = False
    summary: list[str] = []
    recorded_dirs = []
    for index, entry in pending:
        folder = resolve_inside(root, entry.dir)
        database = root / entry.sqlite_database if entry.sqlite_database is not None else None
        if database is not None:
            if failed:
                continue
            if env is not None:
                from sk8r.appenv import apply

                apply(root, env)
                env = None
            db = local_database(folder)
            if db is None or db.path != database:
                failed = True
                print(
                    "sk8r: SQLite no longer matches the approved path. Set up the database and run manage.py migrate manually.",
                    file=sys.stderr,
                )
                continue
        commands = planned_commands[index]
        evidence = record_path(root, profile, index)
        prior = read_regular(evidence)
        if prior is not None:
            journal_record(root, evidence, "modified", prior, None, command="sk8r setup")
            evidence.unlink()
        candidates = set(folder.iterdir())
        candidates.update(resolve_inside(root, path) for path in (*entry.ready, *entry.inputs))
        if database is not None:
            candidates.add(database)
        before = {path for path in candidates if path.exists() or path.is_symlink()}

        entry_failed = False
        for command in commands:
            try:
                folder = resolve_inside(root, entry.dir)
                resolved = resolve_program(root, folder, command[0])
                if resolved is None:
                    raise ValueError(f"program unavailable: {command[0]}")
                if database is not None and resolved.suffix.lower() in (".cmd", ".bat"):
                    raise ValueError("guarded SQLite setup requires a Python launcher executable, not a batch shim")
                if resolved.suffix.lower() in (".cmd", ".bat") and any('"' in arg or "%" in arg for arg in command[1:]):
                    raise ValueError('batch program arguments cannot contain quotes (") or %')
                sys.stdout.flush()
                sys.stderr.flush()
                args = command[1:]
                if database is not None:
                    args = (*args[:-3], "-c", GUARDED_MIGRATE, str(database), *args[-3:])
                result = subprocess.run(
                    [str(resolved), *args],
                    cwd=folder,
                    check=False,
                    stdout=subprocess.PIPE if command_output is not None else None,
                    stderr=subprocess.STDOUT if command_output is not None else None,
                )
                if command_output is not None and result.stdout:
                    print(result.stdout.decode("utf-8", errors="replace"), file=command_output, end="")
                detail = f"exit {result.returncode}"
                entry_failed = result.returncode != 0
                if database is not None and not entry_failed and not database.is_file():
                    entry_failed, detail = True, "migration did not create the approved SQLite file"
            except (OSError, ValueError) as exc:
                entry_failed, detail = True, str(exc)
            if entry_failed:
                failed = True
                summary.append(f"  Failed: {entry.description}: {json.dumps(command)} ({detail})")
                print(f"sk8r: setup command failed: {json.dumps(command)} ({detail})", file=sys.stderr)
                break
        candidates.update(folder.iterdir())
        # A newly created parent owns its contents; avoid overlapping undo records.
        new_paths = sorted(candidates - before, key=lambda path: (len(path.parts), str(path)))
        for path in new_paths:
            if any(path.is_relative_to(parent) for parent in recorded_dirs):
                continue
            if path.is_symlink():
                continue
            if path.is_dir():
                recorded_dirs.append(path)
            elif path.is_file():
                contents = read_regular(path)
                if contents is not None:
                    journal_record(
                        root, path, "created", command="sk8r setup", sha256=hashlib.sha256(contents).hexdigest()
                    )
        if not entry_failed:
            record(root, profile, index, entry)
            summary.append(f"  Completed: {entry.description}")
    # A later setup entry can install more files in a directory created by an earlier one.
    for path in recorded_dirs:
        proof = {}
        try:
            safe_directory(root, path)
            proof["tree_sha256"] = directory_fingerprint(path)
        except (OSError, ValueError) as exc:
            print(f"sk8r: could not fingerprint {path} for undo: {exc}", file=sys.stderr)
        journal_record(root, path, "dir-created", command="sk8r setup", **proof)
    if env is not None:
        from sk8r.appenv import apply

        apply(root, env)
    print("Setup summary:")
    print("\n".join(summary))
    report = Report(tuple(profile_findings(config, profile)))
    print(report.describe())
    return 1 if failed or not report.ready else 0
