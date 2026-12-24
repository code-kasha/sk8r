"""
Written by: Claude Opus 5.6
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import stat
from collections import deque
from collections.abc import Callable, Iterable
from pathlib import Path

from sk8r.guard.commands.context import ProtectedContext, is_ancestor

MAX_NESTED_ENTRIES = 100_000
PACKAGE_FOLDERS = frozenset({
    ".git", "node_modules", ".venv", "venv", "site-packages", "__pycache__", ".tox", ".nox",
})
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


class NestedSearchLimitError(Exception):
    pass


def _is_junction(entry: os.DirEntry[str]) -> bool:
    if os.name != "nt":
        return False
    return bool(entry.stat(follow_symlinks=False).st_file_attributes & _REPARSE_POINT)


def _search(folder: Path, ctx: ProtectedContext) -> str | None:
    queue = deque([str(folder)])
    linked = {os.path.normcase(folder)}
    while queue:
        current = queue.popleft()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    ctx.nested_count[0] += 1
                    if ctx.nested_count[0] > MAX_NESTED_ENTRIES:
                        raise NestedSearchLimitError
                    name = entry.name.casefold()
                    if name == "sk8r.toml":
                        return current
                    if name in PACKAGE_FOLDERS or not entry.is_dir(follow_symlinks=False):
                        continue
                    if _is_junction(entry):
                        real = os.path.normcase(os.path.realpath(entry.path))
                        if real in linked:
                            continue
                        linked.add(real)
                    queue.append(entry.path)
        except OSError:
            continue
    return None


def find_nested_project(folder: Path, ctx: ProtectedContext) -> str | None:
    if folder.name.casefold() in PACKAGE_FOLDERS or (
        not ctx.project_in_temp and is_ancestor(ctx.temp_root, folder)
    ):
        return None
    key = str(folder)
    if key not in ctx.nested_cache:
        ctx.nested_cache[key] = _search(folder, ctx)
    return ctx.nested_cache[key]


def find_project_in_matches(
    base: Path,
    tail: tuple[str, ...],
    ctx: ProtectedContext,
    *,
    list_folder: Callable[[Path], Iterable[tuple[str, bool, bool]] | None],
    matches: Callable[[str, str], bool],
) -> str | None:
    if "**" in tail:
        tail = tail[: tail.index("**") + 1]
    folders = [base]
    for depth, pattern in enumerate(tail, start=1):
        matched: list[Path] = []
        for folder in folders:
            for name, is_dir, is_link in list_folder(folder) or ():
                ctx.nested_count[0] += 1
                if ctx.nested_count[0] > MAX_NESTED_ENTRIES:
                    raise NestedSearchLimitError
                if is_dir and matches(name, pattern) and not (is_link and depth == len(tail)):
                    matched.append(folder / name)
        folders = matched
    for folder in folders:
        if (found := find_nested_project(folder, ctx)) is not None:
            return found
    return None
