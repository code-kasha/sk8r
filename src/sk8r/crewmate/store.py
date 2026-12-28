"""
Written by: GPT-6.3 Astra
Reviewed by: Claude Opus 5.6, Gemini Helium, Claude Opus 5.6, Gemini Helium, Claude Opus 5.6, Gemini 4 Neon, Claude Opus 5.6, Gemini 4 Neon, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/crewmate.md
"""

import hashlib
import os
import sqlite3
import stat
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from sk8r.core.errors import GitError
from sk8r.core.git import CoreGit, RepoInfo


def _checked_path(path: Path) -> Path:
    path = path.parent.parent.resolve() / path.parent.name / path.name
    try:
        directory = path.parent.lstat()
    except FileNotFoundError:
        directory = None
    if directory and (not stat.S_ISDIR(directory.st_mode) or
                      getattr(directory, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Unsafe private directory.")
    return path


def _has_data(path: Path) -> bool:
    try:
        info = _checked_path(path).lstat()
    except FileNotFoundError:
        return False
    if (
        not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError("Unsafe private database.")
    return bool(info.st_size)


def _database(path: Path, *, create: bool = False, readonly: bool = False) -> sqlite3.Connection:
    path = _checked_path(path)
    if create:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix" and path.parent.stat().st_mode & 0o077:
            raise ValueError("Use a private directory for conversation storage.")
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
    _has_data(path)
    return sqlite3.connect(path.absolute().as_uri() + ("?mode=ro" if readonly else "?mode=rw"), uri=True)


def worktree_owner(info: RepoInfo) -> Path | None:
    if not info.is_worktree:
        return info.root
    common = info.common_dir
    problem = "Cannot verify the Git worktree registration. Check git worktree repair."
    try:
        backlink = (info.git_dir / "gitdir").read_text(encoding="utf-8").rstrip("\r\n")
        marker = (info.git_dir / backlink).resolve(strict=True)
    except (OSError, UnicodeError) as error:
        raise ValueError(problem) from error
    if (
        info.git_dir.parent != common / "worktrees"
        or marker != info.root / ".git"
    ):
        raise ValueError(problem)
    return common.parent if common.name == ".git" else None


def _identity(root: Path) -> Path:
    for repo in (root, *root.parents):
        marker = repo / ".git"
        if not marker.exists():
            continue
        if not marker.is_file() or not marker.stat().st_size:
            return root
        try:
            info = CoreGit.discover(repo).info
        except GitError as error:
            raise ValueError("Cannot determine the Git worktree owner. Check git worktree repair.") from error
        if info.root != repo:
            raise ValueError("Unexpected Git worktree root.")
        owner = worktree_owner(info) or info.common_dir
        return owner / root.relative_to(repo)
    return root


def project_map(project: Path, *, legacy: bool = False) -> Path:
    root = project.resolve(strict=True)
    identity = root
    if not legacy:
        for folder in (root, *root.parents):
            if (folder / "sk8r.toml").is_file() or (folder / ".git").exists():
                root = folder
                identity = _identity(root)
                break
    key = hashlib.sha256(os.fsencode(os.path.normcase(identity))).hexdigest()
    folder = Path.home() / ".sk8r-crewmate"
    path = folder / f"{key}.sqlite3"
    if folder.is_symlink() or path.is_symlink() or any(
        path.resolve().is_relative_to(base) for base in (root, identity)
    ):
        raise ValueError("Conversation history needs a private location outside the project.")
    return path


def _check(value: str, limit: int) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise ValueError(f"Expected nonblank text up to {limit} characters.")


def _now() -> str:
    return datetime.now(UTC).isoformat()


class ConversationMap:
    """Keep branch metadata without storing transcripts or changing project records."""

    def __init__(self, path: Path):
        self.path = path

    def remember(
        self,
        *,
        client: str,
        parent: str,
        parent_link: str,
        uri: str,
        link: str,
        topic: str,
        participant: str,
        question: str,
    ) -> None:
        for value in (parent, parent_link, uri, link):
            _check(value, 4096)
        for value in (client, participant, topic):
            _check(value, 160)
        _check(question, 2000)
        if parent == uri:
            raise ValueError("A conversation cannot be its own parent.")
        with closing(_database(self.path, create=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS branches (
                uri TEXT PRIMARY KEY, link TEXT NOT NULL, client TEXT NOT NULL,
                parent TEXT NOT NULL, parent_link TEXT NOT NULL, topic TEXT NOT NULL,
                participant TEXT NOT NULL, question TEXT NOT NULL, created TEXT NOT NULL,
                contribution TEXT, revisited TEXT)""")
            old = db.execute(
                "SELECT parent,client,participant,topic,question FROM branches WHERE uri=?", (uri,)
            ).fetchone()
            if old:
                if old != (parent, client, participant, topic, question):
                    raise ValueError("This conversation already has a different origin.")
                db.execute("UPDATE branches SET link=?,parent_link=? WHERE uri=?", (link, parent_link, uri))
                return
            ancestor = parent
            while True:
                if ancestor == uri:
                    raise ValueError("Conversation links cannot form a cycle.")
                row = db.execute("SELECT parent FROM branches WHERE uri=?", (ancestor,)).fetchone()
                if not row:
                    break
                ancestor = row[0]
            db.execute(
                """INSERT INTO branches
                       (uri,link,client,parent,parent_link,topic,participant,question,created)
                       VALUES (?,?,?,?,?,?,?,?,?)""",
                (uri, link, client, parent, parent_link, topic, participant, question, _now()),
            )

    def update(self, uri: str, *, contribution: str | None = None) -> None:
        """Record the first answer, or mark an explicit return to the conversation."""
        if contribution is not None:
            _check(contribution, 2000)
        if not _has_data(self.path):
            raise ValueError("Unknown conversation.")
        with closing(_database(self.path)) as db, db:
            if contribution is None:
                change = db.execute("UPDATE branches SET revisited=? WHERE uri=?", (_now(), uri))
            else:
                change = db.execute(
                    """UPDATE branches SET contribution=? WHERE uri=?
                    AND (contribution IS NULL OR contribution=?)""",
                    (contribution, uri, contribution),
                )
            if not change.rowcount:
                raise ValueError("Unknown conversation or conflicting first contribution.")

    def find(
        self, *, query: str = "", participant: str = "", unvisited: bool = False, since: str = ""
    ) -> list[dict]:
        if not _has_data(self.path):
            return []
        with closing(_database(self.path, readonly=True)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT * FROM branches WHERE created>=? ORDER BY created, rowid", (since,)
            )
            return [
                dict(row)
                for row in rows
                if (not participant or participant.casefold() == row["participant"].casefold())
                and (not unvisited or not row["revisited"])
                and any(
                    query.casefold() in (row[k] or "").casefold()
                    for k in ("topic", "question", "contribution")
                )
            ]

    def trace(self, uri: str, *, descendants: bool = False) -> list[dict]:
        """Return branch records from the root or traverse children in depth-first order."""
        rows = self.find()
        by_uri = {r["uri"]: r for r in rows}
        children: dict[str, list[str]] = {}
        for row in rows:
            children.setdefault(row["parent"], []).append(row["uri"])
        if uri not in by_uri and uri not in children:
            raise ValueError("Unknown conversation.")
        result = []
        if descendants:
            stack = [(uri, 0)]
            while stack:
                current, depth = stack.pop()
                if current in by_uri:
                    result.append(dict(by_uri[current], depth=depth))
                stack.extend((child, depth + 1) for child in reversed(children.get(current, [])))
            return result
        while uri in by_uri:
            result.append(by_uri[uri])
            uri = by_uri[uri]["parent"]
        return result[::-1]
