"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/paths.md
"""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from sk8r.core.errors import NonRegularFileError, SymlinkRefusedError, UnsafePathError

_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def validate_relative_path(raw: str, *, allow_git_dir: bool = False) -> str:
    if not raw or not raw.strip():
        raise UnsafePathError("Path is empty.", message_id="core.06j")
    if "\x00" in raw:
        raise UnsafePathError("Path contains a NUL character.", message_id="core.06j")
    if "\\" in raw:
        raise UnsafePathError("Use forward slashes (/), not backslashes.", message_id="core.06j")
    if raw.startswith("/") or _WINDOWS_DRIVE_RE.match(raw):
        raise UnsafePathError("Path should be inside the project, not an absolute or drive path.", message_id="core.06j")
    cleaned: list[str] = []
    for part in raw.split("/"):
        if part in ("", "."):
            raise UnsafePathError(f"Path `{raw}` has an empty or dot segment.", message_id="core.06j")
        if part == "..":
            raise UnsafePathError("Path can't contain `..`.", message_id="core.06j")
        cleaned.append(part)
    if not allow_git_dir and any(part.lower() == ".git" for part in cleaned):
        raise UnsafePathError("Path can't point inside `.git`.", message_id="core.06j")
    return "/".join(cleaned)


def validate_glob_pattern(raw: str) -> str:
    normalized = validate_relative_path(raw, allow_git_dir=False)
    for part in normalized.split("/"):
        if "**" in part and part != "**":
            raise UnsafePathError(
                "`**` should be a whole part, such as `src/**` or `**/*.pem`.",
                message_id="core.06k",
            )
    return normalized


def inspect_link_state(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise UnsafePathError(
            f"sk8r: can't verify whether `{path}` is a link: {exc}.",
            message_id="core.09a",
        ) from exc
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x0400)


def is_link_or_reparse(path: Path) -> bool:
    try:
        return inspect_link_state(path)
    except UnsafePathError:
        return False


def assert_safe_private_path(
    state_dir: Path,
    target: Path | None = None,
    *,
    check_target: bool = True,
) -> Path:
    base = state_dir if isinstance(state_dir, Path) else Path(state_dir)
    if inspect_link_state(base):
        raise SymlinkRefusedError(
            f"sk8r: `{base}` is a link, and sk8r doesn't use links for private state. Replace it with a regular folder first.",
            message_id="core.09a",
        )
    if target is None:
        return base
    candidate = target if isinstance(target, Path) else Path(target)
    try:
        rel = candidate.relative_to(base)
        walk_base = base
    except ValueError:
        resolved_base = base.resolve(strict=False)
        try:
            rel = candidate.relative_to(resolved_base)
            walk_base = resolved_base
        except ValueError as exc:
            raise UnsafePathError(f"`{candidate}` is outside `{base}`.", message_id="core.06j") from exc
    current = walk_base
    parts = rel.parts
    if any(part in ("..", ".") for part in parts):
        raise UnsafePathError(f"`{candidate}` contains unsafe path segment.", message_id="core.06j")
    limit = len(parts) if check_target else max(0, len(parts) - 1)
    for part in parts[:limit]:
        current = current / part
        if inspect_link_state(current):
            raise SymlinkRefusedError(
                f"sk8r: `{current}` is a link, and sk8r doesn't use links for private state. Replace it with a regular file or folder first.",
                message_id="core.09a",
            )
    return candidate


def ensure_private_dir(state_dir: Path, subdir: Path | None = None) -> Path:
    base = assert_safe_private_path(state_dir)
    try:
        st = os.lstat(base)
    except FileNotFoundError:
        base.mkdir(parents=True, exist_ok=True)
        assert_safe_private_path(base)
    except OSError as exc:
        raise UnsafePathError(f"sk8r: can't inspect `{base}`: {exc}.", message_id="core.09a") from exc
    else:
        if not stat.S_ISDIR(st.st_mode):
            raise NonRegularFileError(
                f"sk8r: `{base}` isn't a folder; nothing was written.",
                message_id="core.09b",
            )
    if subdir is None or (subdir if isinstance(subdir, Path) else Path(subdir)) == base:
        return base
    target = assert_safe_private_path(base, subdir, check_target=True)
    current = base
    for part in target.relative_to(base).parts:
        current = current / part
        if inspect_link_state(current):
            raise SymlinkRefusedError(
                f"sk8r: `{current}` is a link, and sk8r doesn't use links for private state. Replace it with a regular folder first.",
                message_id="core.09a",
            )
        try:
            st = os.lstat(current)
        except FileNotFoundError:
            try:
                current.mkdir()
            except FileExistsError:
                if inspect_link_state(current):
                    raise SymlinkRefusedError(
                        f"sk8r: `{current}` is a link, and sk8r doesn't use links for private state. Replace it with a regular folder first.",
                        message_id="core.09a",
                    ) from None
                if not stat.S_ISDIR(os.lstat(current).st_mode):
                    raise NonRegularFileError(
                        f"sk8r: `{current}` isn't a folder; nothing was written.",
                        message_id="core.09b",
                    ) from None
        except OSError as exc:
            raise UnsafePathError(f"sk8r: can't inspect `{current}`: {exc}.", message_id="core.09a") from exc
        else:
            if not stat.S_ISDIR(st.st_mode):
                raise NonRegularFileError(
                    f"sk8r: `{current}` isn't a folder; nothing was written.",
                    message_id="core.09b",
                )
    return target


def is_inside_worktree(project_root: Path, candidate: Path) -> bool:
    root = Path(project_root).resolve(strict=False)
    target = Path(candidate).resolve(strict=False)
    try:
        rel = target.relative_to(root)
    except ValueError:
        return False
    return not any(part.lower() == ".git" for part in rel.parts)


def assert_no_links_within(root: Path, target: Path, *, check_target: bool = True) -> None:
    resolved_root = root.resolve(strict=False)
    try:
        rel = target.relative_to(root)
    except ValueError:
        try:
            rel = target.relative_to(resolved_root)
            root = resolved_root
        except ValueError as exc:
            raise UnsafePathError(f"`{target}` is outside `{root}`.", message_id="core.06j") from exc

    current = root
    parts = rel.parts
    if any(part in ("..", ".") for part in parts):
        raise UnsafePathError(f"`{target}` contains unsafe path segment.", message_id="core.06j")
    limit = len(parts) if check_target else max(0, len(parts) - 1)
    for part in parts[:limit]:
        current = current / part
        if is_link_or_reparse(current):
            raise SymlinkRefusedError(
                f"sk8r: `{current}` is a link, and sk8r doesn't write through links. Replace it with a regular file first.",
                message_id="core.09a",
            )


def resolve_project_path(
    root: Path,
    relative_path: str,
    *,
    allow_git_dir: bool = False,
    check_target_symlink: bool = True,
) -> Path:
    normalized = validate_relative_path(relative_path, allow_git_dir=allow_git_dir)
    resolved_root = Path(root).resolve(strict=False)
    candidate = resolved_root.joinpath(*normalized.split("/"))
    assert_no_links_within(resolved_root, candidate, check_target=check_target_symlink)
    resolved_candidate = candidate.resolve(strict=False)
    try:
        resolved_candidate.relative_to(resolved_root)
    except ValueError as exc:
        raise UnsafePathError(
            f"Path `{relative_path}` leads outside the project through a link.",
            message_id="core.06j",
        ) from exc
    return candidate


def resolve_relative_posix(root: Path, target: Path) -> str:
    resolved_root = Path(root).resolve(strict=False)
    resolved_target = Path(target).resolve(strict=False)
    try:
        rel = resolved_target.relative_to(resolved_root)
    except ValueError as exc:
        raise UnsafePathError(f"`{target}` is outside `{root}`.", message_id="core.06j") from exc
    return rel.as_posix()


def resolve_state_dir(
    project_root: Path,
    state_dir: Path | None = None,
    *,
    local_mode: bool = False,
) -> Path:
    root = Path(project_root).resolve(strict=False)
    if state_dir is not None:
        raw_state = Path(state_dir)
        assert_safe_private_path(raw_state)
        resolved = raw_state.resolve(strict=False)
        if local_mode and is_inside_worktree(root, resolved):
            raise UnsafePathError(
                f"sk8r: local mode keeps private state out of the project folder; `{resolved}` is inside `{root}`. Choose a state folder outside the project or inside `.git`.",
                message_id="core.09d",
            )
        return resolved

    dot_git = root / ".git"
    if inspect_link_state(dot_git):
        raise SymlinkRefusedError(
            f"sk8r: `{dot_git}` is a link, and sk8r doesn't use links for private state.",
            message_id="core.09a",
        )
    if dot_git.is_dir():
        candidate = dot_git / "sk8r"
        assert_safe_private_path(dot_git, candidate)
        return candidate
    if dot_git.is_file():
        try:
            text = dot_git.read_text(encoding="utf-8").strip()
        except OSError:
            text = ""
        if text.lower().startswith("gitdir:"):
            raw_gitdir = text.split(":", 1)[1].strip()
            gitdir_raw = Path(raw_gitdir)
            if not gitdir_raw.is_absolute():
                gitdir_raw = root / gitdir_raw
            assert_safe_private_path(gitdir_raw)
            gitdir_path = gitdir_raw.resolve(strict=False)
            raw_candidate = gitdir_path / "sk8r"
            assert_safe_private_path(gitdir_path, raw_candidate)
            candidate = raw_candidate.resolve(strict=False)
            if local_mode and is_inside_worktree(root, candidate):
                raise UnsafePathError(
                    f"sk8r: local mode keeps private state out of the project folder; `{candidate}` is inside `{root}`. Choose a state folder outside the project or inside `.git`.",
                    message_id="core.09d",
                )
            return candidate

    if local_mode:
        raise UnsafePathError(
            f"sk8r: local mode can't store private state inside `{root}` when there is no `.git` folder; pass an explicit `state_dir` outside the project.",
            message_id="core.09d",
        )
    fallback = root / ".sk8r-state"
    assert_safe_private_path(fallback)
    return fallback
