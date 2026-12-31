"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (High)
Date: 2026-12-29
Docs: src/sk8r/docs/code/core/records.md
"""

from __future__ import annotations

import codecs
import re

from sk8r.core.records.models import PulseWarning

_TASK_LINE_RE = re.compile(r"^\s*-\s*\[([ xX])\]\s+((?=[A-Za-z0-9._-]*\d)[A-Za-z][A-Za-z0-9._-]*)\b(.*)$")
_ONEOFF_ID_RE = re.compile(r"^(o[1-9][0-9]*)\b(?::|\s+)?(.*)$")
_TASK_REF_RE = re.compile(r"\b((?=[A-Za-z0-9._-]*\d)[A-Za-z][A-Za-z0-9._-]*)\b")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_FIELD_RE = re.compile(
    r"^(?:- )?(?:(?P<plain>next|in progress):"
    r"|(?P<mark>\*\*|__)(?P<bold>next|in progress)(?::(?P=mark)|(?P=mark):|(?P=mark)$))\s*(?P<value>.*)$",
    re.IGNORECASE,
)


def _pulse_field(stripped: str) -> tuple[str, str] | None:
    match = _FIELD_RE.match(stripped)
    if match is None:
        return None
    return (match["plain"] or match["bold"]).lower(), match["value"].strip()


def is_utf8_text(raw: bytes, *, complete: bool) -> bool:
    try:
        codecs.getincrementaldecoder("utf-8")().decode(raw, final=complete)
    except UnicodeDecodeError:
        return False
    return True


def _update_fence_state(line: str, fence: tuple[str, int] | None) -> tuple[str, int] | None:
    match = _FENCE_RE.match(line)
    if not match:
        return fence
    marker = match.group(1)
    char, length = marker[0], len(marker)
    if fence is None:
        return (char, length)
    if char == fence[0] and length >= fence[1] and not line.strip().lstrip(char):
        return None
    return fence


def parse_pulse_block(text: str) -> tuple[bool, tuple[str, ...], str | None, tuple[int, int] | None]:
    lines = text.splitlines(keepends=True)
    start_idx: int | None = None
    end_idx = len(lines)
    fence: tuple[str, int] | None = None

    for idx, line in enumerate(lines):
        new_fence = _update_fence_state(line, fence)
        if new_fence != fence:
            fence = new_fence
            continue
        if fence is not None:
            continue
        match = _HEADING_RE.match(line.strip())
        if start_idx is None:
            if match and match.group(1) == "##" and match.group(2).strip().lower() == "pulse":
                start_idx = idx
            continue
        if match and len(match.group(1)) <= 2:
            end_idx = idx
            break

    if start_idx is None:
        return False, (), None, None

    in_progress: list[str] = []
    next_step: str | None = None
    in_html_comment = False
    for raw_line in lines[start_idx + 1 : end_idx]:
        stripped = raw_line.strip()
        if in_html_comment:
            if "-->" in stripped:
                in_html_comment = False
            continue
        if not stripped:
            continue
        if stripped.startswith("<!--"):
            if "-->" not in stripped:
                in_html_comment = True
            continue
        field = _pulse_field(stripped)
        if field is not None and field[0] == "next":
            next_step = field[1] or None
            continue
        if field is not None:
            inline = field[1]
            if inline and inline.lower() not in ("none", "nothing", "nothing in progress"):
                in_progress.append(inline)
            continue
        if stripped.startswith("- "):
            item = stripped[2:].strip()
            if item.lower() not in ("nothing in progress", "nothing claimed", "none"):
                in_progress.append(item)

    return True, tuple(in_progress), next_step, (start_idx, end_idx)


def extract_preserved_pulse_lines(section_lines: list[str]) -> tuple[str, ...]:
    preserved: list[str] = []
    in_html_comment = False
    for raw_line in section_lines:
        stripped = raw_line.strip()
        if in_html_comment:
            preserved.append(raw_line.rstrip("\r\n"))
            if "-->" in stripped:
                in_html_comment = False
            continue
        if not stripped:
            continue
        if stripped.startswith("<!--"):
            preserved.append(raw_line.rstrip("\r\n"))
            if "-->" not in stripped:
                in_html_comment = True
            continue
        if _pulse_field(stripped) is not None or stripped.startswith("- "):
            continue
        preserved.append(raw_line.rstrip("\r\n"))
    return tuple(preserved)


def render_pulse_section(
    in_progress: tuple[str, ...],
    next_step: str | None,
    *,
    newline: str = "\n",
    preserved_lines: tuple[str, ...] = (),
) -> str:
    parts = ["## Pulse", "", "- In progress:"]
    parts.extend(f"  - {item}" for item in in_progress) if in_progress else parts.append("  - nothing in progress")
    parts.append(f"- Next: {next_step}" if next_step else "- Next:")
    parts.extend(preserved_lines)
    parts.append("")
    return newline.join(parts) + newline


def parse_task_statuses(plan_text: str) -> dict[str, bool]:
    statuses: dict[str, bool] = {}
    fence: tuple[str, int] | None = None
    for line in plan_text.splitlines():
        new_fence = _update_fence_state(line, fence)
        if new_fence != fence:
            fence = new_fence
            continue
        if fence is not None:
            continue
        match = _TASK_LINE_RE.match(line)
        if match:
            statuses[match.group(2)] = match.group(1).lower() == "x"
    return statuses


def collect_pulse_warnings(
    plan_rel: str,
    clean_in_progress: tuple[str, ...],
    clean_next: str | None,
    task_statuses: dict[str, bool] | None,
) -> list[PulseWarning]:
    warnings: list[PulseWarning] = []
    if not clean_next:
        warnings.append(PulseWarning(code="missing_next", message=f"The Pulse has no Next line ({plan_rel})."))

    seen_oneoffs: set[str] = set()
    for item in clean_in_progress:
        if item.lower().startswith("[x]"):
            warnings.append(
                PulseWarning(
                    code="ticked_item",
                    message=f"Finished item `{item}` is still listed in the Pulse ({plan_rel}).",
                )
            )
        oneoff_match = _ONEOFF_ID_RE.match(item)
        if oneoff_match:
            oid = oneoff_match.group(1)
            if oid in seen_oneoffs:
                warnings.append(
                    PulseWarning(
                        code="duplicate_oneoff",
                        message=f"One-off `{oid}` is listed more than once in the Pulse.",
                    )
                )
            seen_oneoffs.add(oid)

    if task_statuses is not None:
        if clean_next:
            for token in _TASK_REF_RE.findall(clean_next):
                if task_statuses.get(token) is True:
                    warnings.append(
                        PulseWarning(
                            code="next_finished",
                            message=f"Next points to `{token}`, which is already finished ({plan_rel}).",
                        )
                    )
                    break
        for item in clean_in_progress:
            for token in _TASK_REF_RE.findall(item):
                if task_statuses.get(token) is True:
                    warnings.append(
                        PulseWarning(
                            code="in_progress_finished",
                            message=f"`{token}` is finished but still listed in the Pulse ({plan_rel}).",
                        )
                    )
                    break
    return warnings
