"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/doctor.md
"""

from __future__ import annotations

import os
import stat
from collections.abc import Sequence

from sk8r.core.doctor.models import DoctorFinding, HookSpec, HookStatus
from sk8r.core.paths import is_link_or_reparse


def classify_hook(spec: HookSpec) -> HookStatus:
    path = spec.path
    if not spec.trusted:
        return HookStatus(
            name=spec.name,
            state="untrusted",
            detail="hook is marked untrusted.",
            path=path,
        )
    if is_link_or_reparse(path) or is_link_or_reparse(path.parent):
        return HookStatus(
            name=spec.name,
            state="untrusted",
            detail="hook target or parent directory is a symlink or reparse point.",
            path=path,
        )
    if not path.exists():
        if not spec.enabled:
            return HookStatus(
                name=spec.name,
                state="disabled",
                detail="hook is disabled.",
                path=path,
            )
        return HookStatus(
            name=spec.name,
            state="absent",
            detail="hook file is not installed.",
            path=path,
        )
    if not path.is_file():
        return HookStatus(
            name=spec.name,
            state="untrusted",
            detail="hook path is not a regular file.",
            path=path,
        )
    if os.name != "nt":
        mode = os.lstat(path).st_mode
        if bool(mode & (stat.S_IWOTH | stat.S_IWGRP)):
            return HookStatus(
                name=spec.name,
                state="untrusted",
                detail="hook file is group- or world-writable.",
                path=path,
            )
        if spec.require_executable and not bool(mode & stat.S_IXUSR):
            return HookStatus(
                name=spec.name,
                state="disabled",
                detail="hook file is not executable.",
                path=path,
            )
    if not spec.enabled or path.name.endswith(".disabled"):
        return HookStatus(
            name=spec.name,
            state="disabled",
            detail="hook is disabled.",
            path=path,
        )
    if spec.last_failed:
        return HookStatus(
            name=spec.name,
            state="failed",
            detail="hook reported a failure on its last run.",
            path=path,
        )
    if spec.expected_version is not None:
        if spec.installed_version is None:
            return HookStatus(
                name=spec.name,
                state="stale",
                detail=f"hook version is unknown and does not match expected `{spec.expected_version}`.",
                path=path,
            )
        if spec.installed_version != spec.expected_version:
            return HookStatus(
                name=spec.name,
                state="stale",
                detail=(
                    f"hook version `{spec.installed_version}` does not match expected `{spec.expected_version}`."
                ),
                path=path,
            )
    return HookStatus(
        name=spec.name,
        state="working",
        detail="hook is installed and ready.",
        path=path,
    )


def check_hooks(specs: Sequence[HookSpec]) -> tuple[list[HookStatus], list[DoctorFinding]]:
    statuses: list[HookStatus] = []
    findings: list[DoctorFinding] = []
    for spec in specs:
        status = classify_hook(spec)
        statuses.append(status)
        if status.state == "working":
            continue
        group = "broken" if status.state in ("untrusted", "failed") else "tidy"
        findings.append(
            DoctorFinding(
                code=f"hook.{status.state}",
                group=group,
                title=f"Hook `{status.name}` is {status.state}",
                summary=status.detail,
                path=str(status.path) if status.path is not None else None,
            )
        )
    return statuses, findings
