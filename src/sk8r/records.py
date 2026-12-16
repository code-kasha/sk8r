"""Shared records branch inference at the point of use."""

from pathlib import Path

from sk8r.config import Config, ProjectSettings
from sk8r.git import GitError, run_git, run_git_bytes
from sk8r.patterns import matches_any

NO_COMMITS = "This repository has no commits yet."
FIRST_COMMIT_FIX = "Review and commit the generated files to make the repository's first commit."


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
            "Cannot infer records_branch from detached HEAD; switch to a branch or set [project] records_branch in sk8r.toml."
        ) from exc


def resolve_records_branch(root: Path, project: ProjectSettings) -> str:
    """Honor an explicit branch; otherwise infer from local Git refs."""
    return project.records_branch if project.records_branch_explicit else detect_records_branch(root)


def checkout_differences(root: Path, config: Config, head: str, revision: str) -> tuple[int, list[str]]:
    """Count records-only commits and find records that differ in the checkout."""
    behind = int(run_git(["rev-list", "--count", f"{head}..{revision}"], root)) if head != revision else 0
    changed = run_git_bytes(
        ["--no-optional-locks", "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff", revision, "--"], root
    )
    untracked = run_git_bytes(["ls-files", "--others", "--exclude-standard", "-z"], root)
    paths = {path.decode("utf-8", errors="replace") for path in (changed + untracked).split(b"\0") if path}
    patterns = config.records()
    return behind, sorted(path for path in paths if matches_any(patterns, path))


def land_adoption(records: str) -> str:
    """Tell the user where the context pack adoption needs to land."""
    return f"Commit the adoption files on {records!r}, or merge them into it through your usual workflow."


def missing_records_config(records: str) -> str:
    """Describe a settings file present locally but absent from the records branch."""
    return f"sk8r.toml exists in the working tree but is missing from records branch {records!r}."


def missing_records_config_fix(records: str) -> str:
    """Show the two ways to make the settings available on the records branch."""
    return (
        f"Commit sk8r.toml on {records!r} or merge it there through your usual workflow. "
        "To use a different records branch, set [project] records_branch in sk8r.toml."
    )
