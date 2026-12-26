"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/doctor.md
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sk8r.core.records.models import sanitize_display_text

VALID_DOCTOR_GROUPS = frozenset({"broken", "tidy"})
VALID_HOOK_STATES = frozenset({"working", "absent", "disabled", "untrusted", "failed", "stale"})


@dataclass(frozen=True)
class DoctorFinding:
    code: str
    group: str
    title: str
    summary: str
    path: str | None = None
    fix_hint: str | None = None
    owner: str = "core"


@dataclass(frozen=True)
class HookSpec:
    name: str
    path: Path
    expected_version: str | None = None
    installed_version: str | None = None
    enabled: bool = True
    trusted: bool = True
    last_failed: bool = False
    require_executable: bool = False


@dataclass(frozen=True)
class HookStatus:
    name: str
    state: str
    detail: str
    path: Path | None = None


@dataclass(frozen=True)
class DoctorNote:
    code: str
    text: str


@dataclass(frozen=True)
class DoctorReport:
    project_root: Path
    state_dir: Path
    quick: bool
    findings: tuple[DoctorFinding, ...]
    hook_states: tuple[HookStatus, ...]
    checks_run: tuple[str, ...]
    notes: tuple[DoctorNote, ...] = ()

    @property
    def broken(self) -> tuple[DoctorFinding, ...]:
        return tuple(f for f in self.findings if f.group == "broken")

    @property
    def tidy(self) -> tuple[DoctorFinding, ...]:
        return tuple(f for f in self.findings if f.group == "tidy")

    @property
    def is_healthy(self) -> bool:
        return len(self.broken) == 0

    def format_lines(self) -> tuple[str, ...]:
        mode = "quick" if self.quick else "full"
        lines = [
            f"Doctor ({mode}): {len(self.broken)} broken, {len(self.tidy)} tidy",
        ]
        for group_name, items in (("broken", self.broken), ("tidy", self.tidy)):
            for item in items:
                where = f" ({sanitize_display_text(item.path)})" if item.path else ""
                summary = sanitize_display_text(item.summary)
                lines.append(f"[{group_name}] {item.code}{where}: {summary}")
                if item.fix_hint:
                    lines.append(f"  fix: {sanitize_display_text(item.fix_hint)}")
        for note in self.notes:
            lines.append(f"[note] {note.code}: {sanitize_display_text(note.text)}")
        for hook in self.hook_states:
            detail = sanitize_display_text(hook.detail)
            lines.append(f"[hook:{hook.state}] {sanitize_display_text(hook.name)}: {detail}")
        return tuple(lines)
