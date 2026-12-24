"""
Written by: Gemini 4 Neon
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from sk8r.guard.baseline import read_agreement_name

_BASH_DRIVE_RE = re.compile(r"^/([A-Za-z])(?:/(.*))?$")
_PS_PROVIDER_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.-]+):(.*)$")


@dataclass(frozen=True)
class ProtectedContext:
    project_root: Path | None
    git_dirs: tuple[Path, ...]
    protected_files: tuple[Path, ...]
    protected_holders: tuple[Path, ...]
    temp_root: Path
    project_in_temp: bool
    home_dir: Path = field(default_factory=lambda: Path.home().resolve(strict=False))
    dir_cache: dict[str, tuple[tuple[str, bool, bool], ...] | None] = field(default_factory=dict, compare=False, hash=False)
    resolve_cache: dict[str, Path] = field(default_factory=dict, compare=False, hash=False)


def _norm_key(path: Path) -> str:
    text = os.path.normpath(str(path))
    return text.casefold() if os.name == "nt" else text


def same_path(left: Path, right: Path) -> bool:
    if _norm_key(left) == _norm_key(right):
        return True
    try:
        return os.path.samefile(left, right)
    except OSError:
        return False


def is_ancestor(ancestor: Path, descendant: Path) -> bool:
    anc_key = _norm_key(ancestor)
    if anc_key == _norm_key(descendant) or any(_norm_key(p) == anc_key for p in descendant.parents):
        return True
    return same_path(ancestor, descendant) or any(same_path(ancestor, p) for p in descendant.parents)


def strip_extended_prefix(raw: str) -> str:
    if os.name != "nt":
        return raw
    norm = raw.replace("/", "\\")
    if norm[:8].upper() == "\\\\?\\UNC\\":
        return "\\\\" + norm[8:]
    return norm[4:] if norm.startswith("\\\\?\\") else raw


def _strip_fs_provider(raw: str) -> tuple[str, bool]:
    text = raw.strip()
    low = text.lower().replace("/", "\\")
    for prefix in ("microsoft.powershell.core\\filesystem::", "filesystem::"):
        if low.startswith(prefix):
            return text[len(prefix) :], True
    return text, False


def is_non_fs_provider(raw: str) -> bool:
    text, is_fs = _strip_fs_provider(raw)
    if is_fs:
        return False
    match = _PS_PROVIDER_RE.match(text)
    return match is not None and len(match.group(1)) >= 2


def _read_text_quiet(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _collect_git_dirs(root: Path) -> tuple[Path, ...]:
    dot_git = root / ".git"
    found: list[Path] = [dot_git]
    if dot_git.is_file() and not dot_git.is_symlink():
        text = _read_text_quiet(dot_git)
        if text.lower().startswith("gitdir:"):
            raw_dir = text.split(":", 1)[1].strip()
            gitdir = Path(raw_dir)
            gitdir_resolved = (gitdir if gitdir.is_absolute() else root / gitdir).resolve(strict=False)
            found.append(gitdir_resolved)
            commondir_file = gitdir_resolved / "commondir"
            if commondir_file.is_file() and (raw_common := _read_text_quiet(commondir_file)):
                common = Path(raw_common)
                found.append((common if common.is_absolute() else gitdir_resolved / common).resolve(strict=False))
    deduped: list[Path] = []
    for item in found:
        if not any(same_path(item, existing) for existing in deduped):
            deduped.append(item)
    return tuple(deduped)


def _find_project_root(start: Path) -> Path | None:
    resolved = start.resolve(strict=False)
    return next((f for f in (resolved, *resolved.parents) if os.path.lexists(f / "sk8r.toml") or os.path.lexists(f / ".git")), None)


def build_protected_context(
    cwd: Path, *, project_root: Path | None = None, protected_files: Iterable[str] = ()
) -> ProtectedContext:
    root = (
        Path(strip_extended_prefix(str(project_root))).resolve(strict=False)
        if project_root is not None
        else _find_project_root(Path(strip_extended_prefix(str(cwd))))
    )
    temp_root = Path(tempfile.gettempdir()).resolve(strict=False)
    if root is None:
        return ProtectedContext(None, (), (), (), temp_root, False)
    names = dict.fromkeys(("sk8r.toml", read_agreement_name(root), *protected_files))
    files: list[Path] = []
    holders: list[Path] = [root]
    for name in names:
        clean = name.replace("\\", "/").strip("/")
        if not clean:
            continue
        file_path = root.joinpath(*clean.split("/"))
        files.append(file_path)
        current = file_path.parent
        while is_ancestor(root, current) and not same_path(current, root):
            if not any(same_path(current, item) for item in holders):
                holders.append(current)
            current = current.parent
    return ProtectedContext(root, _collect_git_dirs(root), tuple(files), tuple(holders), temp_root, is_ancestor(temp_root, root))


def normalize_shell_path(raw: str, *, shell: str, cwd: Path | None) -> Path | None:
    text = raw.strip()
    if not text:
        return None
    if shell == "powershell":
        text, is_fs = _strip_fs_provider(text)
        if not is_fs and is_non_fs_provider(text):
            return None
    text = strip_extended_prefix(text)
    if text == "~" or text.startswith(("~/", "~\\")):
        rest = text[2:] if len(text) > 2 else ""
        return (Path.home() / rest) if rest else Path.home()
    if os.name == "nt" and shell == "bash":
        if text == "/tmp" or text.startswith("/tmp/"):
            rest = text[5:] if len(text) > 5 else ""
            return (Path(tempfile.gettempdir()) / rest) if rest else Path(tempfile.gettempdir())
        if match := _BASH_DRIVE_RE.match(text):
            rest = (match.group(2) or "").replace("/", "\\")
            return Path(f"{match.group(1).upper()}:\\{rest}")
    candidate = Path(text)
    if candidate.is_absolute():
        return Path(os.path.normpath(str(candidate)))
    return None if cwd is None else Path(os.path.normpath(str(cwd / candidate)))
