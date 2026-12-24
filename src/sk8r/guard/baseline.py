"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Carbon (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

from pathlib import Path

from sk8r.core.errors import GitError, UnsafePathError
from sk8r.core.git.guard import BASE_GIT_OVERRIDES
from sk8r.core.git.runner import empty_hooks_dir, exec_git_raw, sanitized_git_env
from sk8r.core.paths import assert_no_links_within
from sk8r.guard.models import GuardDecision


def _run_git_bytes(folder: Path, *arguments: str) -> tuple[int, bytes]:
    args = [
        "-c",
        f"core.hooksPath={empty_hooks_dir()}",
        *BASE_GIT_OVERRIDES,
        *arguments,
    ]
    try:
        proc = exec_git_raw(
            args,
            project=folder,
            cwd=folder,
            env=sanitized_git_env(),
            timeout=10.0,
            allow_nonzero=True,
        )
    except GitError:
        return 1, b""
    return proc.returncode, proc.stdout


def _normalize_newlines(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def format_leads(leads: tuple[str, ...]) -> str:
    return " or ".join(leads) if leads else "the project lead"


def verify_committed_file(
    project_root: Path,
    file_path: Path,
    *,
    kind: str,
    leads: tuple[str, ...] = (),
) -> GuardDecision | None:
    root = Path(project_root).resolve(strict=False)
    missing_code = "missing_policy" if kind == "policy" else "missing_agreement"
    tampered_code = "tampered_policy" if kind == "policy" else "tampered_agreement"
    lead_label = format_leads(leads)

    if file_path.is_symlink():
        return GuardDecision(
            allowed=False,
            code=tampered_code,
            reason=f"{file_path.name} is a symbolic link and cannot be trusted.",
            leads=leads,
            next_step=f"Ask {lead_label} to replace {file_path.name} with a regular committed file.",
        )
    if not file_path.is_file():
        return GuardDecision(
            allowed=False,
            code=missing_code,
            reason=f"{file_path.name} is missing.",
            leads=leads,
            next_step=f"Ask {lead_label} to supply and commit the approved {file_path.name}.",
        )
    try:
        assert_no_links_within(root, file_path)
        resolved = file_path.resolve(strict=True)
    except (OSError, UnsafePathError):
        return GuardDecision(
            allowed=False,
            code=tampered_code,
            reason=f"{file_path.name} resolves outside the project root.",
            leads=leads,
            next_step=f"Ask {lead_label} to verify the {file_path.name} path.",
        )
    if not resolved.is_relative_to(root):
        return GuardDecision(
            allowed=False,
            code=tampered_code,
            reason=f"{file_path.name} resolves outside the project root.",
            leads=leads,
            next_step=f"Ask {lead_label} to verify the {file_path.name} path.",
        )

    rc, top_bytes = _run_git_bytes(root, "rev-parse", "--show-toplevel")
    if rc != 0 or Path(top_bytes.decode("utf-8", errors="replace").strip()).resolve(strict=False) != root:
        return GuardDecision(
            allowed=False,
            code="no_git_baseline",
            reason=f"{file_path.name} has no project Git baseline.",
            leads=leads,
            next_step=f"Ask {lead_label} to initialize Git and commit {file_path.name}.",
        )

    relative = resolved.relative_to(root).as_posix()
    base_rc, base_bytes = _run_git_bytes(root, "cat-file", "blob", f"HEAD:{relative}")
    if base_rc != 0:
        return GuardDecision(
            allowed=False,
            code="no_git_baseline",
            reason=f"{relative} has no committed baseline in HEAD.",
            leads=leads,
            next_step=f"Ask {lead_label} to verify and commit {relative} before edits.",
        )

    try:
        on_disk = resolved.read_bytes()
    except OSError:
        return GuardDecision(
            allowed=False,
            code=tampered_code,
            reason=f"{relative} could not be read.",
            leads=leads,
            next_step=f"Ask the owner or {lead_label} to inspect {relative}.",
        )
    idx_rc, idx_bytes = _run_git_bytes(root, "cat-file", "blob", f":{relative}")
    if (
        _normalize_newlines(on_disk) != _normalize_newlines(base_bytes)
        or idx_rc != 0
        or idx_bytes != base_bytes
    ):
        return GuardDecision(
            allowed=False,
            code=tampered_code,
            reason=f"{relative} has uncommitted or staged changes.",
            leads=leads,
            next_step="Stop and ask the owner to restore or approve the committed version.",
        )
    return None
