"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Carbon (High), GPT-6.3 Astra, Gemini Helium (Medium), Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-31
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import re
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sk8r.core.errors import GitError, UnsafePathError
from sk8r.core.paths import assert_no_links_within
from sk8r.guard.models import GuardDecision

_BLOB_HEADER = re.compile(rb"[0-9a-f]{40,64} ([a-z]+) ([0-9]+)")


@dataclass(frozen=True)
class CommittedFile:
    head: bytes | None
    index: bytes | None


@dataclass(frozen=True)
class ProjectFile:
    relative_path: str
    data: bytes | None


def _read_objects(folder: Path, names: list[str]) -> list[tuple[bytes, bytes] | None] | None:
    mod = sys.modules[__name__]
    args = [
        "-c",
        f"core.hooksPath={mod.empty_hooks_dir()}",
        *mod.BASE_GIT_OVERRIDES,
        "cat-file",
        "--batch",
    ]

    def batch(options: tuple[str, ...]):
        return mod.exec_git_raw(
            [*options, *args],
            project=folder,
            cwd=folder,
            env={**mod.sanitized_git_env(), "LC_ALL": "C"},
            timeout=10.0,
            allow_nonzero=True,
            stdin="".join(f"{name}\n" for name in names).encode("utf-8", errors="surrogateescape"),
        )

    try:
        proc = batch(())
        if proc.returncode and b"detected dubious ownership" in proc.stderr:
            from sk8r.core.git.runner import host_config_args, probe_safe_host_config

            host = probe_safe_host_config(project=folder)
            directories = tuple(pair for pair in host if pair[0] == "safe.directory")
            if directories:
                proc = batch(host_config_args(directories))
    except GitError:
        return None
    if proc.returncode != 0:
        return None
    output, position = proc.stdout, 0
    objects: list[tuple[bytes, bytes] | None] = []
    for _ in names:
        end = output.find(b"\n", position)
        if end < 0:
            return None
        header, position = output[position:end], end + 1
        if header.endswith((b" missing", b" ambiguous")):
            objects.append(None)
            continue
        match = _BLOB_HEADER.fullmatch(header)
        if match is None:
            return None
        end = position + int(match[2])
        if output[end : end + 1] != b"\n":
            return None
        objects.append((header, output[position:end]))
        position = end + 1
    return objects if position == len(output) else None


def read_committed_files(project_root: Path, relative_paths: Iterable[str]) -> dict[str, CommittedFile] | None:
    paths = [path for path in dict.fromkeys(relative_paths) if not re.search(r"[\r\n\0]", path)]
    names = [name for path in paths for name in (f"HEAD:{path}", f":0:{path}")]
    objects = _read_objects(project_root, ["HEAD:", "HEAD:./", *names])
    if objects is None:
        return None
    top, here, *found = objects
    if top is None or here is None or b" tree " not in top[0] or here[0] != top[0]:
        return None
    blobs = [item[1] if item is not None and b" blob " in item[0] else None for item in found]
    return {
        path: CommittedFile(head=blobs[2 * number], index=blobs[2 * number + 1])
        for number, path in enumerate(paths)
    }


def _normalize_newlines(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def format_leads(leads: tuple[str, ...]) -> str:
    return " or ".join(leads) if leads else "the project lead"


def _codes(kind: str) -> tuple[str, str]:
    return ("missing_policy", "tampered_policy") if kind == "policy" else ("missing_agreement", "tampered_agreement")


def locate_project_file(
    project_root: Path,
    file_path: Path,
    *,
    kind: str,
    leads: tuple[str, ...] = (),
) -> tuple[str | None, GuardDecision | None]:
    root = Path(project_root).resolve(strict=False)
    missing_code, tampered_code = _codes(kind)
    lead_label = format_leads(leads)

    if file_path.is_symlink():
        return None, GuardDecision(
            allowed=False,
            code=tampered_code,
            reason=f"{file_path.name} is a symbolic link and cannot be trusted.",
            leads=leads,
            next_step=f"Ask {lead_label} to replace {file_path.name} with a regular committed file.",
        )
    if not file_path.is_file():
        return None, GuardDecision(
            allowed=False,
            code=missing_code,
            reason=f"{file_path.name} is missing.",
            leads=leads,
            next_step=f"Ask {lead_label} to supply and commit the approved {file_path.name}.",
        )
    try:
        assert_no_links_within(root, file_path)
        return file_path.resolve(strict=True).relative_to(root).as_posix(), None
    except (OSError, UnsafePathError, ValueError):
        return None, GuardDecision(
            allowed=False,
            code=tampered_code,
            reason=f"{file_path.name} resolves outside the project root.",
            leads=leads,
            next_step=f"Ask {lead_label} to verify the {file_path.name} path.",
        )


def read_project_file(
    project_root: Path,
    file_path: Path,
    *,
    kind: str,
    leads: tuple[str, ...] = (),
) -> tuple[ProjectFile | None, GuardDecision | None]:
    relative, issue = locate_project_file(project_root, file_path, kind=kind, leads=leads)
    if relative is None:
        return None, issue
    try:
        data = (Path(project_root).resolve(strict=False) / relative).read_bytes()
    except OSError:
        data = None
    return ProjectFile(relative_path=relative, data=data), None


def compare_with_commit(
    file: ProjectFile,
    committed: dict[str, CommittedFile] | None,
    *,
    kind: str,
    leads: tuple[str, ...] = (),
) -> GuardDecision | None:
    relative = file.relative_path
    tampered_code = _codes(kind)[1]
    lead_label = format_leads(leads)
    if committed is None:
        return GuardDecision(
            allowed=False,
            code="no_git_baseline",
            reason=f"sk8r couldn't verify the Git baseline for {relative}.",
            leads=leads,
            next_step=f"Ask {lead_label} to run `sk8r doctor` and check the repository and its commits.",
        )
    version = committed.get(relative)
    if version is None or version.head is None:
        return GuardDecision(
            allowed=False,
            code="no_git_baseline",
            reason=f"{relative} has no committed baseline in HEAD.",
            leads=leads,
            next_step=f"Ask {lead_label} to verify and commit {relative} before edits.",
        )
    if file.data is None:
        return GuardDecision(
            allowed=False,
            code=tampered_code,
            reason=f"{relative} could not be read.",
            leads=leads,
            next_step=f"Ask the owner or {lead_label} to inspect {relative}.",
        )
    if version.index != version.head or _normalize_newlines(file.data) != _normalize_newlines(version.head):
        return GuardDecision(
            allowed=False,
            code=tampered_code,
            reason=f"{relative} has uncommitted or staged changes.",
            leads=leads,
            next_step="Stop and ask the owner to restore or approve the committed version.",
        )
    return None


def verify_committed_file(
    project_root: Path,
    file_path: Path,
    *,
    kind: str,
    leads: tuple[str, ...] = (),
) -> GuardDecision | None:
    file, issue = read_project_file(project_root, file_path, kind=kind, leads=leads)
    if file is None:
        return issue
    root = Path(project_root).resolve(strict=False)
    committed = read_committed_files(root, [file.relative_path])
    return compare_with_commit(file, committed, kind=kind, leads=leads)


def parse_agreement_name(raw: bytes | str) -> str:
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        parsed = tomllib.loads(text)
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return "AGENTS.md"
    agents = parsed.get("agents")
    name = agents.get("agreement", "AGENTS.md") if isinstance(agents, dict) else "AGENTS.md"
    return name if isinstance(name, str) and name.strip() else "AGENTS.md"


def read_agreement_name(root: Path) -> str:
    policy_path = root / "sk8r.toml"
    if policy_path.is_symlink() or not policy_path.is_file():
        return "AGENTS.md"
    try:
        return parse_agreement_name(policy_path.read_bytes())
    except OSError:
        return "AGENTS.md"


def __getattr__(name: str) -> Any:
    if name == "BASE_GIT_OVERRIDES":
        from sk8r.core.git.guard import BASE_GIT_OVERRIDES

        globals()[name] = BASE_GIT_OVERRIDES
        return BASE_GIT_OVERRIDES
    if name in ("empty_hooks_dir", "exec_git_raw", "sanitized_git_env"):
        from sk8r.core.git import runner

        value = getattr(runner, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
