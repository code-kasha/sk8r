"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import argparse
import os
import shlex
import unicodedata
from collections.abc import Sequence
from typing import Any

from sk8r.cli.extensions.loader import dispatch_after_action, enforce_before_action
from sk8r.cli.format import emit_output
from sk8r.cli.models import EXIT_OK, CliUsageError
from sk8r.core.connection.models import ExtensionFailure
from sk8r.core.doctor import PrivacyRules, privacy_rules, staged_private_paths
from sk8r.core.errors import (
    ConfirmationRequiredError,
    GitError,
    GitOperationForbiddenError,
    SettingsError,
    UnsafePathError,
)
from sk8r.core.git.models import RepoInfo, RepoStatus
from sk8r.core.git.repo import CoreGit
from sk8r.core.paths import validate_relative_path
from sk8r.core.project import Project

_IN_PROGRESS_GIT_MARKERS = (
    "MERGE_HEAD",
    "CHERRY_PICK_HEAD",
    "REVERT_HEAD",
    "REBASE_HEAD",
    "rebase-merge",
    "rebase-apply",
)


def _validate_identity_field(label: str, value: str | None) -> str | None:
    if value is None:
        return None
    if not value.strip() or any(
        unicodedata.category(ch) in ("Cc", "Zl", "Zp") for ch in value
    ):
        raise CliUsageError(f"{label} must be a non-empty single line without control characters.")
    return value


def _validate_commit_args(
    args: argparse.Namespace,
) -> tuple[str, tuple[str, ...] | None, str | None, str | None]:
    message: str = args.message
    if not message or not message.strip():
        raise CliUsageError("Commit message cannot be empty.")
    if "\x00" in message:
        raise CliUsageError("Commit message cannot contain a NUL character.")
    author_name = _validate_identity_field("--author-name", args.author_name)
    author_email = _validate_identity_field("--author-email", args.author_email)
    clean_paths: tuple[str, ...] | None = None
    if args.path is not None:
        clean_paths = tuple(dict.fromkeys(validate_relative_path(p) for p in args.path))
    return message, clean_paths, author_name, author_email


def _check_no_in_progress_git_operation(info: RepoInfo) -> None:
    for marker in _IN_PROGRESS_GIT_MARKERS:
        if (info.git_dir / marker).exists():
            raise GitOperationForbiddenError(
                f"sk8r: repository has an in-progress Git operation ({marker}); "
                "finish or abort it before running `sk8r commit`.",
                message_id="core.10f",
            )


def _check_commit_paths(repo: CoreGit, paths: Sequence[str] | None) -> None:
    if paths is None:
        return
    tracked = set(repo.ls_files(*paths))
    has_head: bool | None = None
    untracked: list[str] = []
    for rel in paths:
        target = repo.info.root / rel
        is_dir_on_disk = not target.is_symlink() and target.is_dir()
        has_tracked_descendant = any(entry.startswith(f"{rel}/") for entry in tracked)
        is_head_tree = False
        if not is_dir_on_disk and not has_tracked_descendant:
            if has_head is None:
                has_head = repo.has_commits()
            if has_head:
                obj_type = repo.run("cat-file", "-t", f"HEAD:{rel}", allow_nonzero=True)
                is_head_tree = obj_type.returncode == 0 and obj_type.stdout.strip() == b"tree"
        if is_dir_on_disk or has_tracked_descendant or is_head_tree:
            raise CliUsageError(
                f"--path `{rel}` is a directory; pass explicit file paths to `sk8r commit`."
            )
        if rel not in tracked and (target.exists() or target.is_symlink()):
            untracked.append(rel)
    if untracked:
        allowed = {
            entry.decode("utf-8", errors="surrogateescape")
            for entry in repo.run(
                "ls-files", "-z", "--others", "--exclude-standard", "--", *untracked
            ).stdout.split(b"\x00")
            if entry
        }
        rejected = [rel for rel in untracked if rel not in allowed]
        if rejected:
            joined = ", ".join(f"`{p}`" for p in rejected)
            raise GitError(
                f"sk8r: ignored or unstageable path(s) cannot be committed: {joined}.",
                message_id="core.10b",
            )


def _commit_privacy_rules(project: Project, repo: CoreGit) -> PrivacyRules:
    try:
        share_handoffs = bool(project.load_settings().get("project", "share_handoffs"))
    except SettingsError:
        share_handoffs = False
    return privacy_rules(repo.info.root, project.state_dir, share_handoffs=share_handoffs)


def _refuse_private_files(
    repo: CoreGit,
    status: RepoStatus,
    paths: Sequence[str] | None,
    rules: PrivacyRules,
) -> None:
    if paths is None:
        found = staged_private_paths(status, rules)
        unstage = "git restore --staged" if repo.has_commits() else "git rm --cached"
        remedy = f"Unstage with `{unstage} -- {shlex.join(found)}`"
    else:
        found = tuple(
            rel for rel in paths if rules.is_private(rel) and os.path.lexists(repo.info.root / rel)
        )
        remedy = "Leave them out of `--path`"
    if found:
        listed = ", ".join(f"`{rel}`" for rel in found)
        raise GitOperationForbiddenError(
            f"sk8r: nothing was committed, because these files look private: {listed}. {remedy}. "
            "To share one on purpose, commit it with Git directly.",
            message_id="core.10f",
        )


def _resolve_branch(repo: CoreGit) -> str | None:
    branch = repo.current_branch()
    if branch is not None:
        return branch
    try:
        head_ref = (repo.info.git_dir / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if head_ref.startswith("ref: refs/heads/"):
        return head_ref.removeprefix("ref: refs/heads/") or None
    return None


def commit_to_dict(
    info: RepoInfo,
    *,
    branch: str | None,
    message: str,
    paths: Sequence[str] | None,
    status: RepoStatus,
    sha: str | None,
    dry_run: bool,
    extension_failures: Sequence[ExtensionFailure] = (),
) -> dict[str, Any]:
    return {
        "ok": True,
        "dry_run": dry_run,
        "committed": sha is not None and not dry_run,
        "sha": sha,
        "branch": branch,
        "root": str(info.root),
        "message": message,
        "paths": list(paths) if paths is not None else None,
        "staged": list(status.staged),
        "extension_failures": [
            {"name": f.name, "stage": f.stage, "reason": f.reason}
            for f in extension_failures
        ],
    }


def cmd_commit(project: Project, args: argparse.Namespace) -> int:
    if project.local_mode:
        raise UnsafePathError(
            "sk8r: local mode keeps project files untouched; commit can't run with --local.",
            message_id="core.09d",
        )
    message, clean_paths, author_name, author_email = _validate_commit_args(args)
    repo = project.git()
    if project.project_root.resolve(strict=False) != repo.info.root.resolve(strict=False):
        raise UnsafePathError(
            f"sk8r: `--project` ({project.project_root}) must be the Git worktree root "
            f"({repo.info.root}) for `sk8r commit`.",
            message_id="core.09d",
        )
    _check_no_in_progress_git_operation(repo.info)
    _check_commit_paths(repo, clean_paths)
    branch = _resolve_branch(repo)
    status = repo.status()
    rules = _commit_privacy_rules(project, repo)
    _refuse_private_files(repo, status, clean_paths, rules)
    branch_label = branch or "detached"

    if args.dry_run:
        lines = [
            f"Dry run: would commit on {branch_label} in {repo.info.root}.",
            f"Message: {message}",
        ]
        if clean_paths is not None:
            lines.append(f"Paths: {', '.join(clean_paths)}")
        else:
            lines.append(f"Staged files: {len(status.staged)}")
            if not status.staged:
                lines.append("Note: nothing is currently staged.")
        payload = commit_to_dict(
            repo.info,
            branch=branch,
            message=message,
            paths=clean_paths,
            status=status,
            sha=None,
            dry_run=True,
        )
        emit_output(lines, payload, as_json=args.json)
        return EXIT_OK

    if not args.yes:
        raise ConfirmationRequiredError(
            "sk8r: nothing changed. Check with --dry-run, then pass --yes to commit.",
            message_id="core.08b",
        )

    action_payload: dict[str, Any] = {
        "action": "commit",
        "project_root": str(project.project_root),
        "repo_root": str(repo.info.root),
        "message": message,
        "paths": clean_paths,
        "staged": tuple(status.staged),
    }
    enforce_before_action(project, "commit", action_payload)
    _refuse_private_files(repo, repo.status(), clean_paths, rules)

    sha = repo.commit(
        message,
        paths=clean_paths,
        author_name=author_name,
        author_email=author_email,
    )
    branch = _resolve_branch(repo)
    branch_label = branch or "detached"
    post_status = repo.status()
    after_failures = dispatch_after_action(project, {**action_payload, "sha": sha})

    lines = [
        f"Committed {sha[:7]} on {branch_label} in {repo.info.root}.",
        f"Message: {message}",
    ]
    if clean_paths is not None:
        lines.append(f"Paths: {', '.join(clean_paths)}")
    for failure in after_failures:
        lines.append(f"[warn] {failure.name} ({failure.stage}): {failure.reason}")
    payload = commit_to_dict(
        repo.info,
        branch=branch,
        message=message,
        paths=clean_paths,
        status=post_status,
        sha=sha,
        dry_run=False,
        extension_failures=after_failures,
    )
    emit_output(lines, payload, as_json=args.json)
    return EXIT_OK
