"""Shared records branch inference at the point of use."""

from pathlib import Path

from sk8r.config import ProjectSettings
from sk8r.git import GitError, run_git


class RecordsBranchError(ValueError):
    """A detached checkout has no inferred records branch."""


def detect_records_branch(root: Path) -> str:
    """Prefer an existing ``main``, then ``master``, otherwise HEAD's branch (even unborn).

    Checking ``master`` before HEAD keeps a feature branch of a ``master`` repository from
    becoming the records branch just because it is checked out.
    """
    for name in ("main", "master"):
        try:
            run_git(["show-ref", "--verify", "--quiet", f"refs/heads/{name}"], root)
            return name
        except GitError:
            pass
    try:
        return run_git(["symbolic-ref", "--quiet", "--short", "HEAD"], root).strip()
    except GitError as exc:
        raise RecordsBranchError(
            "Cannot infer records_branch from detached HEAD; switch to a branch or set [project] records_branch in sk8r.toml. Nothing written."
        ) from exc


def resolve_records_branch(root: Path, project: ProjectSettings) -> str:
    """Honor an explicit branch; otherwise infer from local Git refs."""
    return project.records_branch if project.records_branch_explicit else detect_records_branch(root)
