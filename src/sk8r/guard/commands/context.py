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
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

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


def _norm_key(path: Path) -> str:
    text = os.path.normpath(str(path))
    return text.casefold() if os.name == "nt" else text


def _same_path(left: Path, right: Path) -> bool:
    if _norm_key(left) == _norm_key(right):
        return True
    try:
        return os.path.samefile(left, right)
    except OSError:
        return False


def _is_ancestor(ancestor: Path, descendant: Path) -> bool:
    if _same_path(ancestor, descendant):
        return True
    return any(_same_path(ancestor, parent) for parent in descendant.parents)


def _strip_extended_prefix(raw: str) -> str:
    if os.name != "nt":
        return raw
    normalized = raw.replace("/", "\\")
    if normalized[:8].upper() == "\\\\?\\UNC\\":
        return "\\\\" + normalized[8:]
    if normalized.startswith("\\\\?\\"):
        return normalized[4:]
    return raw


def _strip_fs_provider(raw: str) -> tuple[str, bool]:
    text = raw.strip()
    low = text.lower()
    for prefix in ("microsoft.powershell.core\\filesystem::", "filesystem::"):
        if low.startswith(prefix):
            return text[len(prefix) :], True
    return text, False


def _is_non_fs_provider(raw: str) -> bool:
    text, is_fs = _strip_fs_provider(raw)
    if is_fs:
        return False
    match = _PS_PROVIDER_RE.match(text)
    return match is not None and len(match.group(1)) >= 2


def _read_agreement_name(root: Path) -> str:
    policy_path = root / "sk8r.toml"
    if policy_path.is_symlink() or not policy_path.is_file():
        return "AGENTS.md"
    try:
        data = tomllib.loads(policy_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return "AGENTS.md"
    agents = data.get("agents")
    name = agents.get("agreement", "AGENTS.md") if isinstance(agents, dict) else "AGENTS.md"
    return name if isinstance(name, str) and name.strip() else "AGENTS.md"


def _collect_git_dirs(root: Path) -> tuple[Path, ...]:
    dot_git = root / ".git"
    found: list[Path] = [dot_git]
    if dot_git.is_file() and not dot_git.is_symlink():
        try:
            text = dot_git.read_text(encoding="utf-8").strip()
        except OSError:
            text = ""
        if text.lower().startswith("gitdir:"):
            raw_dir = text.split(":", 1)[1].strip()
            gitdir = Path(raw_dir)
            if not gitdir.is_absolute():
                gitdir = root / gitdir
            gitdir_resolved = gitdir.resolve(strict=False)
            found.append(gitdir_resolved)
            commondir_file = gitdir_resolved / "commondir"
            if commondir_file.is_file():
                try:
                    raw_common = commondir_file.read_text(encoding="utf-8").strip()
                except OSError:
                    raw_common = ""
                if raw_common:
                    common = Path(raw_common)
                    if not common.is_absolute():
                        common = gitdir_resolved / common
                    found.append(common.resolve(strict=False))
    deduped: list[Path] = []
    for item in found:
        if not any(_same_path(item, existing) for existing in deduped):
            deduped.append(item)
    return tuple(deduped)


def _find_project_root(start: Path) -> Path | None:
    resolved = start.resolve(strict=False)
    for folder in (resolved, *resolved.parents):
        if os.path.lexists(folder / "sk8r.toml") or os.path.lexists(folder / ".git"):
            return folder
    return None


def build_protected_context(
    cwd: Path,
    *,
    project_root: Path | None = None,
    protected_files: Iterable[str] = (),
) -> ProtectedContext:
    root = (
        Path(_strip_extended_prefix(str(project_root))).resolve(strict=False)
        if project_root is not None
        else _find_project_root(Path(_strip_extended_prefix(str(cwd))))
    )
    temp_root = Path(tempfile.gettempdir()).resolve(strict=False)
    if root is None:
        return ProtectedContext(None, (), (), (), temp_root, False)

    git_dirs = _collect_git_dirs(root)
    agreement = _read_agreement_name(root)
    names = dict.fromkeys(("sk8r.toml", agreement, *protected_files))
    files: list[Path] = []
    holders: list[Path] = [root]
    for name in names:
        clean = name.replace("\\", "/").strip("/")
        if not clean:
            continue
        file_path = root.joinpath(*clean.split("/"))
        files.append(file_path)
        current = file_path.parent
        while _is_ancestor(root, current) and not _same_path(current, root):
            if not any(_same_path(current, item) for item in holders):
                holders.append(current)
            current = current.parent
    return ProtectedContext(
        project_root=root,
        git_dirs=git_dirs,
        protected_files=tuple(files),
        protected_holders=tuple(holders),
        temp_root=temp_root,
        project_in_temp=_is_ancestor(temp_root, root),
    )


def normalize_shell_path(raw: str, *, shell: str, cwd: Path | None) -> Path | None:
    text = raw.strip()
    if not text:
        return None
    if shell == "powershell":
        text, is_fs = _strip_fs_provider(text)
        if not is_fs and _is_non_fs_provider(text):
            return None
    text = _strip_extended_prefix(text)
    if text == "~" or text.startswith(("~/", "~\\")):
        rest = text[2:] if len(text) > 2 else ""
        base = Path.home()
        return base / rest if rest else base
    if os.name == "nt" and shell == "bash":
        if text == "/tmp" or text.startswith("/tmp/"):
            rest = text[5:] if len(text) > 5 else ""
            base = Path(tempfile.gettempdir())
            return base / rest if rest else base
        if match := _BASH_DRIVE_RE.match(text):
            drive = match.group(1).upper()
            rest = (match.group(2) or "").replace("/", "\\")
            return Path(f"{drive}:\\{rest}")
    candidate = Path(text)
    if candidate.is_absolute():
        return Path(os.path.normpath(str(candidate)))
    if cwd is None:
        return None
    return Path(os.path.normpath(str(cwd / candidate)))
