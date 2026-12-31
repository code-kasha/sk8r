"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-29
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from sk8r.guard.commands import context, nested
from sk8r.guard.commands.decisions import stop_decision, unclear_decision, unclear_folder_decision
from sk8r.guard.commands.git_glob import PATTERN_CHARS, GitGlob, clean_pattern
from sk8r.guard.models import GuardDecision

_VALID_MAGICS = frozenset({"", "top", "icase", "glob", "literal", "exclude"})
_MAX_WORKTREES = 256
_MAX_PATTERN_CHARS = 1000


def parse_git_pathspec(
    raw: str, *, literal: bool, glob: bool, icase: bool
) -> tuple[str, bool, bool, bool, bool, bool] | None:
    is_top = is_exclude = False
    is_literal, is_glob, is_icase = literal, glob, icase
    pattern = raw
    if raw.startswith(":("):
        close = raw.find(")")
        if close < 0:
            return None
        kws = [part.strip() for part in raw[2:close].split(",")]
        if any(kw not in _VALID_MAGICS for kw in kws):
            return None
        is_top = "top" in kws
        is_exclude = "exclude" in kws
        is_icase = is_icase or "icase" in kws
        if "literal" in kws:
            is_literal, is_glob = True, False
        elif "glob" in kws:
            is_glob, is_literal = True, False
        pattern = raw[close + 1 :]
    elif raw.startswith(":"):
        idx = 1
        while idx < len(raw) and raw[idx] in "/!^":
            if raw[idx] == "/":
                is_top = True
            else:
                is_exclude = True
            idx += 1
        if idx < len(raw) and raw[idx] == ":":
            idx += 1
        elif idx == 1:
            return None
        pattern = raw[idx:]
    return pattern, is_top, is_exclude, is_icase, is_literal, is_glob


def _rel_posix(path: Path, base: Path) -> str | None:
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        try:
            return path.resolve(strict=False).relative_to(base.resolve(strict=False)).as_posix()
        except ValueError:
            return None


def _is_guard(path: Path, ctx: context.ProtectedContext) -> bool:
    if ctx.is_guard_path is None or ctx.project_root is None:
        return False
    rel = _rel_posix(path, ctx.project_root)
    return bool(rel and rel != "." and ctx.is_guard_path(rel))


def check_git_pattern_in_cwd(
    pattern: str,
    raw: str,
    cwd: Path | None,
    ctx: context.ProtectedContext,
    *,
    shell: str,
    is_glob: bool,
    is_icase: bool,
) -> GuardDecision | None:
    if cwd is None:
        return unclear_folder_decision(raw, shell=shell)
    if len(pattern) > _MAX_PATTERN_CHARS:
        return unclear_decision("The Git path pattern is too long to check safely.")
    is_absolute = pattern.startswith("/") or re.match(r"[A-Za-z]:[\\/]", pattern)
    up, cleaned = clean_pattern(pattern)
    parts = cleaned.split("/")
    first = next((i for i, p in enumerate(parts) if any(c in p for c in PATTERN_CHARS)), len(parts))
    if is_absolute:
        folder = ("/" if pattern.startswith("/") else "") + "/".join(parts[:first]) + "/"
        if (start := context.normalize_shell_path(folder, shell=shell, cwd=cwd)) is None:
            return unclear_folder_decision(raw, shell=shell)
        cwd, parts, first, up = start, parts[first:], 0, 0
    for _ in range(up):
        cwd = cwd.parent
    pattern = "/".join(parts)
    glob = GitGlob(pattern, pathname=is_glob, icase=is_icase or os.name == "nt")
    for prot in ctx.protected_files:
        if (rel := _rel_posix(prot, cwd)) and glob.matches(rel):
            rule = "guard_file" if _is_guard(prot, ctx) else "owner_managed"
            return stop_decision(f"`{raw}` matches owner-managed file `{prot.name}`.", raw, rule=rule)
    for gd in ctx.git_dirs:
        if (rel := _rel_posix(gd, cwd)) and glob.matches(rel):
            return stop_decision(f"`{raw}` matches the project's Git history.", raw, rule="git_history")
    for holder in ctx.protected_holders:
        if (rel := _rel_posix(holder, cwd)) and rel != "." and glob.matches(rel):
            rule = (
                "owner_managed"
                if any(context.is_ancestor(holder, p) and not _is_guard(p, ctx) for p in ctx.protected_files)
                else "guard_file"
            )
            return stop_decision(f"`{raw}` matches a folder holding protected sk8r files.", raw, rule=rule)
    if (
        ctx.is_guard_path is not None
        and ctx.project_root is not None
        and context.same_path(cwd, ctx.project_root)
        and ctx.is_guard_path(pattern)
    ):
        return stop_decision(f"`{raw}` targets a file that can switch off a sk8r guard.", raw, rule="guard_file")
    if is_icase and os.name != "nt":
        first = 0
    base = context.normalize_shell_path("/".join(parts[:first]) or ".", shell=shell, cwd=cwd)
    if base is None or not base.is_dir():
        return None
    stack = [base.resolve(strict=False)]
    cwd_res = cwd.resolve(strict=False)
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    ctx.nested_count[0] += 1
                    if ctx.nested_count[0] > nested.MAX_NESTED_ENTRIES:
                        return unclear_decision(f"`{raw}` spans too many files to verify safely.", raw)
                    name_cf = entry.name.casefold()
                    if name_cf == ".git" or name_cf in nested.PACKAGE_FOLDERS:
                        continue
                    entry_path = Path(entry.path)
                    rel = _rel_posix(entry_path, cwd_res)
                    matched = rel is not None and glob.matches(rel)
                    if matched and ctx.is_guard_path is not None and ctx.project_root is not None:
                        proj_rel = _rel_posix(entry_path, ctx.project_root)
                        if proj_rel and ctx.is_guard_path(proj_rel):
                            return stop_decision(
                                f"`{raw}` targets `{proj_rel}`, which can switch off a sk8r guard.", raw, rule="guard_file"
                            )
                    if matched and name_cf == "sk8r.toml":
                        return stop_decision(f"`{raw}` matches another sk8r project's sk8r.toml.", raw, rule="other_project")
                    if entry.is_dir(follow_symlinks=False):
                        if matched and os.path.lexists(entry_path / "sk8r.toml"):
                            return stop_decision(f"`{raw}` matches another sk8r project.", raw, rule="other_project")
                        stack.append(entry_path)
        except OSError:
            continue
    return None


def matching_worktrees(target: str, ctx: context.ProtectedContext) -> tuple[list[Path], bool]:
    norm = tuple(p for p in re.split(r"[\\/]", target.strip()) if p and p != ".")
    if not norm:
        return [], False
    matched: list[Path] = []
    for gd in ctx.git_dirs:
        wt_root = gd / "worktrees"
        if not wt_root.is_dir():
            continue
        try:
            with os.scandir(wt_root) as it:
                for count, entry in enumerate(it):
                    if count >= _MAX_WORKTREES:
                        return [], True
                    gitdir_file = Path(entry.path) / "gitdir"
                    if not entry.is_dir(follow_symlinks=False) or not gitdir_file.is_file():
                        continue
                    text = gitdir_file.read_text(encoding="utf-8").strip()
                    if not text:
                        continue
                    raw_path = Path(text)
                    wt_path = (raw_path if raw_path.is_absolute() else Path(entry.path) / raw_path).parent
                    parts = wt_path.parts
                    if len(parts) >= len(norm):
                        tail = parts[-len(norm) :]
                        eq = (
                            all(a.casefold() == b.casefold() for a, b in zip(tail, norm, strict=True))
                            if os.name == "nt"
                            else tail == norm
                        )
                        if eq:
                            matched.append(wt_path)
        except OSError:
            continue
    return matched, False
