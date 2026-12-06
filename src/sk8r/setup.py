"""Explicitly confirmed setup execution; no other command executes setup entries.

The complete plan is printed before prompting or executing. Commands inherit
stdio and run sequentially without a shell. Paths are rechecked before each
command so an earlier command cannot redirect a later working directory outside
the repository through a symlink.
"""

import hashlib
import json
import subprocess
import sys
from typing import IO, Any

from sk8r.config import Config
from sk8r.doctor import Report, profile_findings, resolve_program
from sk8r.journal import check_writable, directory_fingerprint, safe_directory
from sk8r.journal import record as journal_record
from sk8r.paths import resolve_inside
from sk8r.programs import program_name
from sk8r.safewrite import read_regular
from sk8r.setup_records import check_record_paths, record, record_path
from sk8r.start import build_plan, describe_program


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
    print(f"setup profile: {profile}")
    for entry in entries:
        print(f"setup: {entry.description}")
        print(f"  dir: {entry.dir}\n  folder: {resolve_inside(root, entry.dir)}")
        for command in entry.commands:
            folder = resolve_inside(root, entry.dir)
            program = program_name(folder, command[0])
            print(f"  command: {json.dumps((program, *command[1:]))}")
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
    for index, entry in enumerate(entries):
        evidence = record_path(root, profile, index)
        prior = read_regular(evidence)
        if prior is not None:
            journal_record(root, evidence, "modified", prior, None, command="sk8r setup")
            evidence.unlink()
        folder = resolve_inside(root, entry.dir)
        candidates = set(folder.iterdir())
        candidates.update(resolve_inside(root, path) for path in (*entry.ready, *entry.inputs))
        before = {path for path in candidates if path.exists() or path.is_symlink()}

        entry_failed = False
        for command in entry.commands:
            try:
                folder = resolve_inside(root, entry.dir)
                resolved = resolve_program(root, folder, command[0])
                if resolved is None:
                    raise ValueError(f"program unavailable: {command[0]}")
                if resolved.suffix.lower() in (".cmd", ".bat") and any('"' in arg or "%" in arg for arg in command[1:]):
                    raise ValueError('batch program arguments cannot contain quotes (") or %')
                sys.stdout.flush()
                sys.stderr.flush()
                result = subprocess.run(
                    [str(resolved), *command[1:]],
                    cwd=folder,
                    check=False,
                    stdout=subprocess.PIPE if command_output is not None else None,
                    stderr=subprocess.STDOUT if command_output is not None else None,
                )
                if command_output is not None and result.stdout:
                    print(result.stdout.decode("utf-8", errors="replace"), file=command_output, end="")
                detail = f"exit {result.returncode}"
                entry_failed = result.returncode != 0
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
