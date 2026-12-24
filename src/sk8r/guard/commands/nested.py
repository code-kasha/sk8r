"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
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


def _leads_to_new_folder(entry: os.DirEntry[str], linked: set[str]) -> bool:
    try:
        if not entry.is_dir(follow_symlinks=False):
            return False
        if os.name != "nt" or not entry.stat(follow_symlinks=False).st_file_attributes & _REPARSE_POINT:
            return True
        real = os.path.normcase(os.path.realpath(entry.path))
    except OSError:
        return False
    is_new = real not in linked
    linked.add(real)
    return is_new


def _search(folder: Path, ctx: ProtectedContext) -> str | None:
    queue = deque([str(folder)])
    linked = {os.path.normcase(os.path.realpath(folder))}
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
                    if name not in PACKAGE_FOLDERS and _leads_to_new_folder(entry, linked):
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


def expand_wildcard(
    base: Path,
    tail: tuple[str, ...],
    ctx: ProtectedContext,
    *,
    list_folder: Callable[[Path], Iterable[tuple[str, bool, bool]]],
    matches: Callable[[str, str], bool],
) -> list[tuple[Path, bool, bool]]:
    if "**" in tail:
        tail = tail[: tail.index("**") + 1]
    folders = [base]
    found: list[tuple[Path, bool, bool]] = []
    for pattern in tail:
        found = []
        for folder in folders:
            for name, is_dir, is_link in list_folder(folder):
                ctx.nested_count[0] += folder is not base
                if ctx.nested_count[0] > MAX_NESTED_ENTRIES:
                    raise NestedSearchLimitError
                if matches(name, pattern):
                    found.append((folder / name, is_dir, is_link))
        folders = [path for path, is_dir, _ in found if is_dir]
    return found
