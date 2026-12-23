"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/git.md
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable

from sk8r.core.errors import GitError
from sk8r.core.git.guard import validate_ref_name
from sk8r.core.git.models import CommitInfo, RepoStatus, StatusEntry
from sk8r.core.paths import validate_relative_path

GitRunner = Callable[..., subprocess.CompletedProcess[bytes]]


def has_commits(run: GitRunner) -> bool:
    return run("rev-parse", "--verify", "--quiet", "HEAD", allow_nonzero=True).returncode == 0


def head_commit(run: GitRunner) -> str | None:
    proc = run("rev-parse", "--verify", "--quiet", "HEAD", allow_nonzero=True)
    return (proc.stdout.decode("utf-8").strip() or None) if proc.returncode == 0 else None


def current_branch(run: GitRunner) -> str | None:
    proc = run("rev-parse", "--abbrev-ref", "HEAD", allow_nonzero=True)
    if proc.returncode == 0:
        branch = proc.stdout.decode("utf-8").strip()
        return None if branch == "HEAD" else branch
    sym = run("rev-parse", "--symbolic-full-name", "HEAD", allow_nonzero=True)
    if sym.returncode == 0:
        full = sym.stdout.decode("utf-8").strip()
        if full.startswith("refs/heads/"):
            return full.removeprefix("refs/heads/")
    return None


def local_branches(run: GitRunner) -> tuple[str, ...]:
    proc = run("branch", "--list", "--format=%(refname:short)")
    return tuple(line.strip() for line in proc.stdout.decode("utf-8").splitlines() if line.strip())


def repo_status(run: GitRunner) -> RepoStatus:
    parts = run("status", "--porcelain=v1", "-z", "-uall").stdout.split(b"\x00")
    entries: list[StatusEntry] = []
    idx = 0
    while idx < len(parts):
        token = parts[idx]
        idx += 1
        if len(token) < 4:
            continue
        xy = token[:2].decode("ascii", errors="replace")
        path = token[3:].decode("utf-8", errors="surrogateescape")
        entries.append(StatusEntry(path=path, index_status=xy[0], worktree_status=xy[1]))
        if xy[0] in ("R", "C"):
            idx += 1
    return RepoStatus(entries=tuple(entries))


def read_blob(run: GitRunner, ref: str, relative_path: str, *, max_bytes: int = 262144) -> bytes:
    clean_ref, clean_path = validate_ref_name(ref), validate_relative_path(relative_path)
    obj = f"{clean_ref}:{clean_path}"
    size_proc = run("cat-file", "-s", obj, allow_nonzero=True)
    if size_proc.returncode != 0:
        raise GitError(f"sk8r: `{clean_path}` isn't committed at `{clean_ref}`.", message_id="core.19")
    size = int(size_proc.stdout.decode("ascii").strip())
    if size > max_bytes:
        raise GitError(
            f"sk8r: `{clean_path}` at `{clean_ref}` ({size} bytes) exceeds the {max_bytes}-byte read limit.",
            message_id="core.19",
        )
    return run("cat-file", "-p", obj).stdout


def ahead_behind(run: GitRunner, base_ref: str, head_ref: str = "HEAD") -> tuple[int, int]:
    ref_range = f"{validate_ref_name(base_ref)}...{validate_ref_name(head_ref)}"
    proc = run("rev-list", "--left-right", "--count", ref_range)
    parts = proc.stdout.decode("ascii").strip().split()
    if len(parts) != 2:
        raise GitError("sk8r: unexpected rev-list output.", message_id="core.10b")
    return int(parts[1]), int(parts[0])


def recent_commits(run: GitRunner, *, limit: int = 10, ref: str = "HEAD") -> tuple[CommitInfo, ...]:
    if not has_commits(run):
        return ()
    proc = run("log", f"-n{max(1, limit)}", "--format=%H%x1f%s%x1f%an%x1f%aI%x1e", validate_ref_name(ref))
    items: list[CommitInfo] = []
    for record in proc.stdout.decode("utf-8", errors="replace").split("\x1e"):
        fields = record.strip("\r\n").split("\x1f")
        if len(fields) == 4:
            items.append(CommitInfo(sha=fields[0], subject=fields[1], author_name=fields[2], author_date=fields[3]))
    return tuple(items)


def history_paths(run: GitRunner) -> frozenset[str]:
    head = ("HEAD",) if has_commits(run) else ()
    proc = run(
        "log", "--branches", "--tags", "--remotes", "--root", "-c", "--no-renames",
        "--name-only", "-z", "--format=", *head,
    )
    return frozenset(
        item.lstrip(b"\n").decode("utf-8", errors="surrogateescape")
        for item in proc.stdout.split(b"\x00")
        if item.strip(b"\n")
    )


def ls_files(run: GitRunner, *paths: str) -> tuple[str, ...]:
    if paths:
        clean = tuple(validate_relative_path(p) for p in paths)
        proc = run("ls-files", "-z", "--", *clean)
    else:
        proc = run("ls-files", "-z")
    return tuple(
        item.decode("utf-8", errors="surrogateescape")
        for item in proc.stdout.split(b"\x00")
        if item
    )
