"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/git.md
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RepoInfo:
    root: Path
    git_dir: Path
    common_dir: Path
    is_worktree: bool


@dataclass(frozen=True)
class StatusEntry:
    path: str
    index_status: str
    worktree_status: str


@dataclass(frozen=True)
class RepoStatus:
    entries: tuple[StatusEntry, ...]

    @property
    def staged(self) -> tuple[str, ...]:
        return tuple(e.path for e in self.entries if e.index_status not in (" ", "?"))

    @property
    def unstaged(self) -> tuple[str, ...]:
        return tuple(e.path for e in self.entries if e.worktree_status not in (" ", "?"))

    @property
    def untracked(self) -> tuple[str, ...]:
        return tuple(
            e.path for e in self.entries if e.index_status == "?" and e.worktree_status == "?"
        )

    @property
    def is_clean(self) -> bool:
        return len(self.entries) == 0


@dataclass(frozen=True)
class CommitInfo:
    sha: str
    subject: str
    author_name: str
    author_date: str
