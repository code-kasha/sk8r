"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/git.md
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable

from sk8r.core.errors import GitError
from sk8r.core.git.inspect import has_commits, head_commit
from sk8r.core.git.models import RepoInfo
from sk8r.core.paths import validate_relative_path

GitRunner = Callable[..., subprocess.CompletedProcess[bytes]]
RollbackFn = Callable[[list[str]], None]


def _commit_paths(
    info: RepoInfo,
    run: GitRunner,
    rollback_untracked: RollbackFn,
    message: str,
    paths: list[str] | tuple[str, ...],
    identity: dict[str, str] | None,
) -> None:
    clean_paths = list(dict.fromkeys(validate_relative_path(p) for p in paths))
    if not clean_paths:
        raise GitError("sk8r: no paths given to commit.", message_id="core.10b")
    tracked = {
        entry.decode("utf-8", errors="surrogateescape")
        for entry in run("ls-files", "-z", "--", *clean_paths).stdout.split(b"\x00")
        if entry
    }
    has_head: bool | None = None
    untracked: list[str] = []
    for rel in clean_paths:
        if rel in tracked:
            continue
        if (info.root / rel).exists():
            untracked.append(rel)
            continue
        if has_head is None:
            has_head = has_commits(run)
        if has_head and run("cat-file", "-e", f"HEAD:{rel}", allow_nonzero=True).returncode == 0:
            continue
        raise GitError(f"sk8r: `{rel}` doesn't exist to commit.", message_id="core.10b")

    if untracked:
        run("add", "-N", "--", *untracked)
    try:
        run(
            "commit",
            "--no-verify",
            "--no-gpg-sign",
            "--only",
            "-m",
            message,
            "--",
            *clean_paths,
            extra_config=identity,
        )
    except (GitError, OSError):
        if untracked:
            try:
                rollback_untracked(untracked)
            except (GitError, OSError):
                pass
        raise


def commit_changes(
    info: RepoInfo,
    run: GitRunner,
    rollback_untracked: RollbackFn,
    message: str,
    *,
    paths: list[str] | tuple[str, ...] | None = None,
    author_name: str | None = None,
    author_email: str | None = None,
) -> str:
    if not message or not message.strip():
        raise GitError("sk8r: commit message can't be empty.", message_id="core.10b")
    identity = {
        **({"user.name": author_name} if author_name is not None else {}),
        **({"user.email": author_email} if author_email is not None else {}),
    }
    if paths is None:
        run("commit", "--no-verify", "--no-gpg-sign", "-m", message, extra_config=identity or None)
    else:
        _commit_paths(info, run, rollback_untracked, message, paths, identity or None)

    sha = head_commit(run)
    if sha is None:
        raise GitError("sk8r: commit finished without updating HEAD.", message_id="core.10b")
    return sha
