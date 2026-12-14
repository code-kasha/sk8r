"""Minimal Git access: argument lists only, explicit UTF-8, failures are errors."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path
from time import monotonic

from sk8r.programs import tool
from sk8r.safewrite import SafeWriteError


class GitError(RuntimeError):
    """Git is unavailable, or a Git command failed."""


class OutsideGitError(GitError):
    """The folder is outside a Git working tree and repository."""


class PrivateLinkError(SafeWriteError):
    """A link makes this worktree's private evidence unsafe to use."""


def private_path(root: Path, relative: str | Path) -> Path:
    """Find a private path, checking for links from the per-worktree sk8r directory down."""
    name = Path(relative)
    if name.anchor or ".." in name.parts:
        raise ValueError(f"invalid private path: {relative}")
    base = root / run_git(["rev-parse", "--git-path", "sk8r"], root).strip()
    path = base.parent
    for part in (base.name, *name.parts):
        path /= part
        try:
            status = path.lstat()
        except FileNotFoundError:
            continue
        junction = sys.platform == "win32" and status.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT
        if stat.S_ISLNK(status.st_mode) or junction:
            raise PrivateLinkError(f"{path} is a link; sk8r does not write through links")
    return path


def run_git(args: list[str], cwd: Path) -> str:
    """Run ``git <args>`` in ``cwd`` and return its standard output.

    A missing Git executable or a non-zero exit is raised as :class:`GitError`;
    a failed command is never treated as empty output.
    """
    try:
        completed = subprocess.run(
            [tool("git"), "-c", "core.fsmonitor=false", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitError("Git is not installed or not on PATH") from exc
    except NotADirectoryError as exc:
        raise GitError(f"not a folder: {cwd}") from exc
    if completed.returncode != 0:
        detail = completed.stderr.strip() or f"exit code {completed.returncode}"
        raise GitError(f"git {' '.join(args)} failed: {detail}")
    return completed.stdout


def find_root(start: Path) -> Path:
    """Return the root of the Git working tree that contains ``start``."""
    if not start.exists():
        raise GitError(f"folder does not exist: {start}")
    if not start.is_dir():
        raise GitError(f"not a folder: {start}")
    try:
        output = run_git(["rev-parse", "--show-toplevel"], start)
    except GitError as exc:
        if "not a git repository" in str(exc).lower():
            raise OutsideGitError(
                f"not inside a Git repository: {start}\n"
                "Open the project's Git repository, or run `git init` in the project folder to create one."
            ) from exc
        raise
    top = output.strip()
    if not top:
        raise GitError(f"Git reported no working tree for {start} (is it a bare repository?)")
    return Path(top).resolve()


def run_git_bytes(args: list[str], cwd: Path) -> bytes:
    """Read Git output without lossy text decoding."""
    try:
        result = subprocess.run(
            [tool("git"), "-c", "core.fsmonitor=false", *args], cwd=cwd, capture_output=True, check=False
        )
    except OSError as exc:
        raise GitError(f"cannot run Git: {exc}") from exc
    if result.returncode:
        raise GitError(f"git {' '.join(args)} failed: {result.stderr.decode('utf-8', errors='replace').strip()}")
    return result.stdout


def read_git(
    root: Path, deadline: float, args: list[str], *, stdin: bytes = b"", optional: bool = False, trust: bool = False
) -> bytes:
    """Run a read-only Git probe with time remaining on a shared deadline and no lazy fetches.

    ``trust`` lets this one command read ``root`` when another account owns it. No Git setting is changed.
    """
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    trusted = ["-c", f"safe.directory={root.as_posix()}"] if trust else []
    result = subprocess.run(
        [tool("git"), "--no-optional-locks", "-c", "core.fsmonitor=false", *trusted, *args],
        cwd=root,
        input=stdin,
        capture_output=True,
        check=not optional,
        timeout=remaining,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"},
    )
    return result.stdout
