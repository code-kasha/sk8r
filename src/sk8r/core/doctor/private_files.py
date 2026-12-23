"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/doctor.md
"""

from __future__ import annotations

import shlex
from collections.abc import Iterable

from sk8r.core.doctor.models import DoctorFinding
from sk8r.core.doctor.private_names import PrivacyRules
from sk8r.core.errors import GitError
from sk8r.core.git import CoreGit, RepoStatus

_MAX_LISTED = 5
_GUIDE = "`sk8r docs read using/privacy.md`"


def staged_private_paths(status: RepoStatus, rules: PrivacyRules) -> tuple[str, ...]:
    return tuple(
        entry.path
        for entry in status.entries
        if entry.index_status not in (" ", "?", "D") and rules.is_private(entry.path)
    )


def _list_paths(paths: Iterable[str]) -> str:
    ordered = sorted(paths)
    shown = ", ".join(f"`{path}`" for path in ordered[:_MAX_LISTED])
    extra = len(ordered) - _MAX_LISTED
    return f"{shown} and {extra} more" if extra > 0 else shown


def _count(number: int) -> str:
    return "1 private file" if number == 1 else f"{number} private files"


def check_staged_private_files(status: RepoStatus, rules: PrivacyRules) -> list[DoctorFinding]:
    return [
        DoctorFinding(
            code="private.staged",
            group="broken",
            title="Private file staged for commit",
            summary=f"`{rel}` looks like a private or secret file and is staged for commit.",
            path=rel,
            fix_hint=f"Unstage `{rel}` with `git restore --staged -- {shlex.quote(rel)}` and add it to `.gitignore`.",
        )
        for rel in staged_private_paths(status, rules)
    ]


def check_unignored_private_files(status: RepoStatus, rules: PrivacyRules) -> list[DoctorFinding]:
    found = [rel for rel in status.untracked if rules.is_private(rel)]
    if not found:
        return []
    return [
        DoctorFinding(
            code="private.unignored",
            group="tidy",
            title="Private files that Git does not ignore",
            summary=f"`git add -A` would stage {_count(len(found))}: {_list_paths(found)}.",
            path=found[0] if len(found) == 1 else None,
            fix_hint=f"Add them to `.gitignore`, or to `.git/info/exclude` to keep their names private too. See {_GUIDE}.",
        )
    ]


def check_tracked_private_files(tracked: Iterable[str], rules: PrivacyRules) -> list[DoctorFinding]:
    return [
        DoctorFinding(
            code="private.tracked",
            group="broken",
            title="Private file already tracked in Git",
            summary=f"`{rel}` looks like a private or secret file and is already tracked in Git.",
            path=rel,
            fix_hint=f"Stop tracking `{rel}` with `git rm --cached -- {shlex.quote(rel)}` and rotate any exposed secrets.",
        )
        for rel in tracked
        if rules.is_private(rel)
    ]


def check_private_history(repo: CoreGit, tracked: Iterable[str], rules: PrivacyRules) -> list[DoctorFinding]:
    try:
        past = repo.history_paths()
    except GitError as exc:
        return [
            DoctorFinding(
                code="private.history_unchecked",
                group="tidy",
                title="Earlier commits were not checked",
                summary=f"Doctor couldn't check earlier commits for private files: {exc}",
                fix_hint=f"See {_GUIDE} to check them yourself.",
            )
        ]
    found = [rel for rel in past.difference(tracked) if rules.is_private(rel)]
    if not found:
        return []
    return [
        DoctorFinding(
            code="private.history",
            group="tidy",
            title="Private files in earlier commits",
            summary=f"Earlier commits still contain {_count(len(found))}: {_list_paths(found)}.",
            path=found[0] if len(found) == 1 else None,
            fix_hint=f"Replace any exposed secrets first. Then see {_GUIDE} before pushing or cleaning up history.",
        )
    ]
