"""
Written by: GPT-6.2 Sol
Reviewed by: GPT-6.3 Astra, Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

from pathlib import Path

from sk8r.core.errors import Sk8rError
from sk8r.core.paths import resolve_project_path
from sk8r.core.project import Project
from sk8r.core.records.models import sanitize_display_text
from sk8r.core.records.pulse_format import parse_pulse_block
from sk8r.handoff import open_handoff_service

_MAX_PLAN_BYTES = 262144
_MAX_PULSE_LINE_CHARS = 160


def _read_pulse_summary(project: Project) -> tuple[tuple[str, ...], str | None]:
    loaded = project.load_settings()
    plan_rel = str(loaded.get("project", "plan"))
    base = project.state_dir if project.local_mode else project.project_root
    plan_file = resolve_project_path(
        base, plan_rel, allow_git_dir=project.local_mode, check_target_symlink=True
    )
    if not plan_file.is_file():
        return (), None
    with plan_file.open("rb") as handle:
        raw = handle.read(_MAX_PLAN_BYTES + 1)
    if len(raw) > _MAX_PLAN_BYTES:
        return (), None
    found, in_progress, next_step, _ = parse_pulse_block(raw.decode("utf-8", errors="replace"))
    if not found:
        return (), None
    return in_progress, next_step


def _clip_line(text: str) -> str:
    clean = sanitize_display_text(text)
    if len(clean) <= _MAX_PULSE_LINE_CHARS:
        return clean
    return clean[: _MAX_PULSE_LINE_CHARS - 3].rstrip() + "..."


def session_summary(project_root: Path) -> str:
    if not (project_root / "sk8r.toml").is_file() and not (project_root / ".sk8r").is_dir():
        return ""

    lines: list[str] = []
    try:
        project = Project(project_root)
    except (Sk8rError, OSError, ValueError):
        return ""

    try:
        in_progress, next_step = _read_pulse_summary(project)
        if in_progress:
            safe_items = ", ".join(_clip_line(item) for item in in_progress[:3])
            lines.append(_clip_line(f"sk8r Pulse (in progress): {safe_items}"))
        if next_step:
            lines.append(_clip_line(f"sk8r Pulse (next): {next_step}"))
    except (Sk8rError, OSError, ValueError):
        pass

    try:
        open_count = open_handoff_service(project).count_open()
        if open_count > 0:
            noun = "handoff" if open_count == 1 else "handoffs"
            lines.append(f"sk8r: {open_count} open {noun} available (`sk8r handoff list`).")
    except (Sk8rError, OSError, ValueError):
        pass

    return "\n".join(lines)
