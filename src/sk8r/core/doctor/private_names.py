"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-27
Docs: src/sk8r/docs/code/core/doctor.md
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path, PurePosixPath

from sk8r.core.errors import Sk8rError
from sk8r.core.paths import is_inside_worktree, resolve_project_path

_SANITIZED_MARKERS = frozenset({"example", "sample", "template", "dist"})
_ENV_DEFAULT_MARKERS = frozenset({"default", "defaults"})
_PRIVATE_EXACT_NAMES = frozenset(
    {
        ".env",
        ".npmrc",
        ".pypirc",
        ".netrc",
        ".credentials.json",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "id_dsa",
        "credentials.json",
        "secrets.json",
        "secrets.toml",
        "secrets.yaml",
        "secrets.yml",
    }
)
_PRIVATE_SUFFIXES = (".pem", ".key", ".p12", ".pfx")
_CONFIG_DATA_SUFFIXES = frozenset(
    {
        ".json",
        ".toml",
        ".yaml",
        ".yml",
        ".ini",
        ".cfg",
        ".conf",
        ".env",
        ".properties",
        ".xml",
        ".key",
        ".pem",
        ".p12",
        ".pfx",
        ".txt",
        ".local",
    }
)

_RECORD_ID = r"[a-z]+-\d+-\d+-[0-9a-f]{12}"
_STATE_FILES = {
    "backups": re.compile(rf"\.?{_RECORD_ID}\.(bak|append|[0-9a-f]{{12}}\.undone)((\.[0-9a-f]{{8}})?\.tmp)?"),
    "locks": re.compile(r"write\.lock"),
    "undo": re.compile(r"history(\.last_good)?\.jsonl"),
    "unfinished": re.compile(rf"{_RECORD_ID}\.part|recovery-{_RECORD_ID}\.json"),
}
_STAGE_FILE_RE = re.compile(r"\.sk8r-(stage|undo)-.*\.tmp")
HANDOFF_FILE_RE = re.compile(r"[0-9]{8}T[0-9]{6}Z-[a-f0-9]{6,16}\.md", re.IGNORECASE)


def _match_segments(path_parts: tuple[str, ...], pat_parts: tuple[str, ...]) -> bool:
    if not pat_parts:
        return not path_parts
    head = pat_parts[0]
    if head == "**":
        if _match_segments(path_parts, pat_parts[1:]):
            return True
        return bool(path_parts) and _match_segments(path_parts[1:], pat_parts)
    if not path_parts:
        return False
    return fnmatch.fnmatchcase(path_parts[0], head) and _match_segments(path_parts[1:], pat_parts[1:])


def _matches_shared_pattern(norm: str, pattern: str) -> bool:
    clean_pat = pattern.replace("\\", "/").strip("/")
    if not clean_pat:
        return False
    return _match_segments(PurePosixPath(norm).parts, PurePosixPath(clean_pat).parts)


def is_sanitized_template_path(relative_path: str) -> bool:
    name = PurePosixPath(relative_path).name.lower()
    if not name:
        return False
    is_env_file = name.startswith(".env.")
    markers = _SANITIZED_MARKERS | _ENV_DEFAULT_MARKERS if is_env_file else _SANITIZED_MARKERS
    tokens = [part for part in name.lstrip(".").split(".") if part]
    for token in tokens:
        if token in markers:
            return True
        for marker in markers:
            if token.endswith((f"-{marker}", f"_{marker}")):
                return True
            if token.startswith((f"{marker}-", f"{marker}_")):
                return True
    return False


def _is_sk8r_state(parts: tuple[str, ...]) -> bool:
    name = parts[-1]
    parent = parts[-2] if len(parts) > 1 else ""
    if name == "pulse_notices.json" or _STAGE_FILE_RE.fullmatch(name):
        return True
    pattern = _STATE_FILES.get(parent)
    return pattern is not None and pattern.fullmatch(name) is not None


def _is_ai_client_private(parts: tuple[str, ...]) -> bool:
    if parts[-2:] == (".codex", "auth.json") or parts[-1].endswith(".local.md"):
        return True
    return any(pair == (".claude", "agent-memory-local") for pair in pairwise(parts))


def is_private_file_path(
    relative_path: str,
    *,
    allow_shared_patterns: tuple[str, ...] = (),
    state_dir_rel: str | None = None,
    share_handoffs: bool = False,
) -> bool:
    norm = relative_path.replace("\\", "/").strip("/")
    if not norm:
        return False
    parts = PurePosixPath(norm).parts
    lowered = tuple(part.lower() for part in parts)
    if ".sk8r-state" in lowered:
        return True
    if state_dir_rel:
        clean_state = state_dir_rel.replace("\\", "/").strip("/").lower()
        if clean_state and f"{norm.lower()}/".startswith(f"{clean_state}/"):
            return True
    for pattern in allow_shared_patterns:
        if _matches_shared_pattern(norm, pattern):
            return False
    if HANDOFF_FILE_RE.fullmatch(parts[-1]):
        return not share_handoffs
    if _is_sk8r_state(lowered) or _is_ai_client_private(lowered):
        return True
    if is_sanitized_template_path(norm):
        return False
    name = lowered[-1]
    if name in _PRIVATE_EXACT_NAMES:
        return True
    if name.startswith(".env."):
        return True
    if any(name.endswith(suffix) for suffix in _PRIVATE_SUFFIXES):
        return True
    suffix = PurePosixPath(name).suffix
    if suffix not in _CONFIG_DATA_SUFFIXES:
        return False
    tokens = [part for part in name.lstrip(".").split(".") if part]
    if "local" in tokens and len(tokens) >= 2:
        return True
    return "secrets" in tokens or "secret" in tokens


@dataclass(frozen=True)
class PrivacyRules:
    allow_shared_patterns: tuple[str, ...] = ()
    state_dir_rel: str | None = None
    share_handoffs: bool = False

    def is_private(self, relative_path: str) -> bool:
        return is_private_file_path(
            relative_path,
            allow_shared_patterns=self.allow_shared_patterns,
            state_dir_rel=self.state_dir_rel,
            share_handoffs=self.share_handoffs,
        )


def privacy_rules(
    repo_root: Path,
    state_dir: Path,
    *,
    allow_shared_patterns: tuple[str, ...] = (),
    share_handoffs: bool = False,
) -> PrivacyRules:
    state_dir_rel: str | None = None
    if state_dir != repo_root and is_inside_worktree(repo_root, state_dir):
        state_dir_rel = state_dir.relative_to(repo_root).as_posix()
    return PrivacyRules(allow_shared_patterns, state_dir_rel, share_handoffs)


def _strip_windows_aliases(relative_path: str) -> str:
    parts = relative_path.replace("\\", "/").split("/")
    cleaned = [part.split(":", 1)[0].rstrip(" .") for part in parts]
    return "/".join(part for part in cleaned if part)


def _has_git_segment(relative_path: str) -> bool:
    return any(part.lower() == ".git" for part in relative_path.replace("\\", "/").split("/") if part)


def is_private_project_path(
    root: Path,
    relative_path: str,
    *,
    rules: PrivacyRules | None = None,
    allow_git_dir: bool = False,
) -> bool:
    check = rules.is_private if rules is not None else is_private_file_path
    if (not allow_git_dir and _has_git_segment(relative_path)) or check(relative_path):
        return True
    alias_cleaned = _strip_windows_aliases(relative_path)
    if alias_cleaned:
        if not allow_git_dir and _has_git_segment(alias_cleaned):
            return True
        if alias_cleaned != relative_path and check(alias_cleaned):
            return True
    try:
        target = resolve_project_path(
            root,
            relative_path,
            allow_git_dir=allow_git_dir,
            check_target_symlink=True,
        )
    except Sk8rError:
        return False
    resolved_root = Path(root).resolve(strict=False)
    try:
        resolved_target = target.resolve(strict=True) if target.exists() else target.resolve(strict=False)
    except OSError:
        resolved_target = target.resolve(strict=False)
    try:
        resolved_rel = resolved_target.relative_to(resolved_root).as_posix()
    except ValueError:
        return False
    resolved_alias = _strip_windows_aliases(resolved_rel)
    if not allow_git_dir and (_has_git_segment(resolved_rel) or _has_git_segment(resolved_alias)):
        return True
    return check(resolved_rel) or check(resolved_alias)
