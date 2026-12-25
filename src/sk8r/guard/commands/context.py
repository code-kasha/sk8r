"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from sk8r.guard.baseline import read_agreement_name

_OTHER_TILDE_RE = re.compile(r"^~[-+0-9A-Za-z_]")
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
    dir_cache: dict[str, tuple[tuple[str, bool, bool], ...] | None] = field(
        default_factory=dict, compare=False, hash=False
    )
    resolve_cache: dict[str, Path] = field(default_factory=dict, compare=False, hash=False)
    nested_cache: dict[str, str | None] = field(default_factory=dict, compare=False, hash=False)
    is_guard_path: Callable[[str], bool] | None = None
    nested_count: list[int] = field(default_factory=lambda: [0], compare=False, hash=False)


@lru_cache(maxsize=8_192)
def _file_identity(path: str) -> tuple[int, int] | None:
    try:
        found = os.stat(path)
    except OSError:
        return None
    return found.st_dev, found.st_ino


def _norm_key(path: Path) -> str:
    text = os.path.normpath(str(path))
    return text.casefold() if os.name == "nt" else text


def same_path(left: Path, right: Path) -> bool:
    if _norm_key(left) == _norm_key(right):
        return True
    left_id = _file_identity(str(left))
    return left_id is not None and left_id == _file_identity(str(right))


def parts_ancestor(ancestor: Path, descendant: Path) -> bool:
    anc, desc = ancestor.parts, descendant.parts
    if len(anc) > len(desc):
        return False
    if os.name == "nt":
        return all(x.casefold() == y.casefold() for x, y in zip(anc, desc, strict=False))
    return desc[: len(anc)] == anc


def is_ancestor(ancestor: Path, descendant: Path) -> bool:
    if parts_ancestor(ancestor, descendant):
        return True
    return same_path(ancestor, descendant) or any(same_path(ancestor, p) for p in descendant.parents)


_DRIVE_PATH_RE = re.compile(r"\\\\\?\\[A-Za-z]:\\")


def strip_extended_prefix(raw: str) -> str:
    if os.name != "nt":
        return raw
    norm = raw.replace("/", "\\")
    if norm[:8].upper() == "\\\\?\\UNC\\":
        return "\\\\" + norm[8:]
    return norm[4:] if _DRIVE_PATH_RE.match(norm) else raw


def plain_path_text(raw: str, *, shell: str) -> str:
    return strip_extended_prefix(_strip_fs_provider(raw)[0] if shell == "powershell" else raw.strip())


def is_device_path(raw: str, *, shell: str) -> bool:
    if os.name != "nt":
        return False
    plain = plain_path_text(raw, shell=shell).replace("/", "\\")
    return plain.startswith(("\\\\?\\", "\\\\.\\", "\\??\\"))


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
            raw_dir = Path(text.split(":", 1)[1].strip())
            gitdir = (raw_dir if raw_dir.is_absolute() else root / raw_dir).resolve(strict=False)
            found.append(gitdir)
            if (gitdir / "commondir").is_file() and (raw_c := _read_text_quiet(gitdir / "commondir")):
                c = Path(raw_c)
                found.append((c if c.is_absolute() else gitdir / c).resolve(strict=False))
    deduped: list[Path] = []
    for item in found:
        if not any(same_path(item, existing) for existing in deduped):
            deduped.append(item)
    return tuple(deduped)


def build_protected_context(
    cwd: Path, *, project_root: Path | None = None, protected_files: Iterable[str] = (),
    is_guard_path: Callable[[str], bool] | None = None,
) -> ProtectedContext:
    _file_identity.cache_clear()
    if project_root is not None:
        root: Path | None = Path(strip_extended_prefix(str(project_root))).resolve(strict=False)
    else:
        start = Path(strip_extended_prefix(str(cwd))).resolve(strict=False)
        root = next(
            (
                f for f in (start, *start.parents)
                if os.path.lexists(f / "sk8r.toml") or os.path.lexists(f / ".git")
            ),
            None,
        )
    temp_root = Path(tempfile.gettempdir()).resolve(strict=False)
    if root is None:
        return ProtectedContext(None, (), (), (), temp_root, False)
    files, holders = [], [root]
    for name in dict.fromkeys(("sk8r.toml", read_agreement_name(root), *protected_files)):
        clean = name.replace("\\", "/").strip("/")
        if not clean:
            continue
        file_path = root.joinpath(*clean.split("/"))
        files.append(file_path)
        cur = file_path.parent
        while is_ancestor(root, cur) and not same_path(cur, root):
            if not any(same_path(cur, item) for item in holders):
                holders.append(cur)
            cur = cur.parent
    return ProtectedContext(
        root, _collect_git_dirs(root), tuple(files), tuple(holders),
        temp_root, is_ancestor(temp_root, root), is_guard_path=is_guard_path,
    )


def normalize_shell_path(raw: str, *, shell: str, cwd: Path | None) -> Path | None:
    text = raw.strip()
    if not text or is_device_path(text, shell=shell):
        return None
    if shell == "powershell":
        text, is_fs = _strip_fs_provider(text)
        if not is_fs and (m := _PS_PROVIDER_RE.match(text)) and len(m.group(1)) >= 2:
            return None
        text = text if os.name == "nt" else text.replace("\\", "/")
    text = strip_extended_prefix(text)
    if text == "~" or text.startswith(("~/", "~\\")):
        return (Path.home() / text[2:]) if len(text) > 2 else Path.home()
    if shell == "bash" and _OTHER_TILDE_RE.match(text):
        return None
    if os.name == "nt" and shell == "bash":
        if text == "/tmp" or text.startswith("/tmp/"):
            temp = Path(tempfile.gettempdir())
            return (temp / text[5:]) if len(text) > 5 else temp
        if match := _BASH_DRIVE_RE.match(text):
            rest = (match.group(2) or "").replace("/", "\\")
            return Path(f"{match.group(1).upper()}:\\{rest}")
    candidate = Path(text)
    if candidate.is_absolute():
        return Path(os.path.normpath(str(candidate)))
    return None if cwd is None else Path(os.path.normpath(str(cwd / candidate)))
