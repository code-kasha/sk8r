"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/doctor.md
"""

from __future__ import annotations

import fnmatch
import shlex
from pathlib import PurePosixPath

from sk8r.core.doctor.models import DoctorFinding
from sk8r.core.git import CoreGit

_SANITIZED_MARKERS = frozenset({"example", "sample", "template", "dist"})
_ENV_DEFAULT_MARKERS = frozenset({"default", "defaults"})
_PRIVATE_EXACT_NAMES = frozenset(
    {
        ".env",
        ".npmrc",
        ".pypirc",
        ".netrc",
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
            if token.endswith(f"-{marker}") or token.endswith(f"_{marker}"):
                return True
            if token.startswith(f"{marker}-") or token.startswith(f"{marker}_"):
                return True
    return False


def is_private_file_path(
    relative_path: str,
    *,
    allow_shared_patterns: tuple[str, ...] = (),
    state_dir_rel: str | None = None,
) -> bool:
    norm = relative_path.replace("\\", "/").strip("/")
    if not norm:
        return False
    parts = PurePosixPath(norm).parts
    if ".sk8r-state" in parts:
        return True
    if state_dir_rel:
        clean_state = state_dir_rel.replace("\\", "/").strip("/")
        if clean_state and (norm == clean_state or norm.startswith(f"{clean_state}/")):
            return True
    for pattern in allow_shared_patterns:
        if _matches_shared_pattern(norm, pattern):
            return False
    if is_sanitized_template_path(norm):
        return False
    name = parts[-1].lower()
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
    if "secrets" in tokens or "secret" in tokens:
        return True
    return False


def check_staged_private_files(
    repo: CoreGit,
    *,
    allow_shared_patterns: tuple[str, ...] = (),
    state_dir_rel: str | None = None,
) -> list[DoctorFinding]:
    status = repo.status()
    findings: list[DoctorFinding] = []
    for entry in status.entries:
        if entry.index_status in (" ", "?", "D"):
            continue
        rel = entry.path
        if is_private_file_path(
            rel,
            allow_shared_patterns=allow_shared_patterns,
            state_dir_rel=state_dir_rel,
        ):
            quoted = shlex.quote(rel)
            findings.append(
                DoctorFinding(
                    code="private.staged",
                    group="broken",
                    title="Private file staged for commit",
                    summary=f"`{rel}` looks like a private or secret file and is staged for commit.",
                    path=rel,
                    fix_hint=f"Unstage `{rel}` with `git restore --staged -- {quoted}` and add it to `.gitignore`.",
                )
            )
    return findings


def check_tracked_private_files(
    repo: CoreGit,
    *,
    allow_shared_patterns: tuple[str, ...] = (),
    state_dir_rel: str | None = None,
) -> list[DoctorFinding]:
    tracked = repo.ls_files()
    findings: list[DoctorFinding] = []
    for rel in tracked:
        if is_private_file_path(
            rel,
            allow_shared_patterns=allow_shared_patterns,
            state_dir_rel=state_dir_rel,
        ):
            quoted = shlex.quote(rel)
            findings.append(
                DoctorFinding(
                    code="private.tracked",
                    group="broken",
                    title="Private file already tracked in Git",
                    summary=f"`{rel}` looks like a private or secret file and is already tracked in Git.",
                    path=rel,
                    fix_hint=f"Stop tracking `{rel}` with `git rm --cached -- {quoted}` and rotate any exposed secrets.",
                )
            )
    return findings
