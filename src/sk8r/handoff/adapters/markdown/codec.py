"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Carbon (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/handoff.md
"""

from __future__ import annotations

from sk8r.core.errors import HandoffError
from sk8r.handoff.models import (
    Handoff,
    HandoffSummary,
    validate_handoff,
    validate_handoff_id,
    validate_handoff_status,
)

_HEADER_DELIM = "---"
_SECTION_NEXT = "## Next Steps"
_SECTION_REFS = "## Refs"
_SECTION_NOTES = "## Notes"


def render_handoff_markdown(handoff: Handoff) -> str:
    clean = validate_handoff(handoff)
    lines = [
        _HEADER_DELIM,
        f"id: {clean.handoff_id}",
        f"created_at: {clean.created_at}",
        f"from: {clean.from_actor}",
    ]
    if clean.to_actor is not None:
        lines.append(f"to: {clean.to_actor}")
    lines.append(f"status: {clean.status}")
    if clean.branch is not None:
        lines.append(f"branch: {clean.branch}")
    if clean.head_commit is not None:
        lines.append(f"head_commit: {clean.head_commit}")
    lines.append(f"summary: {clean.summary}")
    lines.append(_HEADER_DELIM)

    if clean.next_steps:
        lines.extend(["", _SECTION_NEXT, ""])
        lines.extend(f"- {step}" for step in clean.next_steps)
    if clean.refs:
        lines.extend(["", _SECTION_REFS, ""])
        lines.extend(f"- {ref}" for ref in clean.refs)
    if clean.notes:
        lines.extend(["", _SECTION_NOTES, "", clean.notes])

    return "\n".join(lines) + "\n"


def _split_header_and_body(text: str) -> tuple[dict[str, str], str]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if not lines or lines[0].strip() != _HEADER_DELIM:
        raise HandoffError("Malformed handoff file: missing opening `---` header delimiter.")
    header: dict[str, str] = {}
    end_idx: int | None = None
    for idx in range(1, len(lines)):
        line = lines[idx]
        if line.strip() == _HEADER_DELIM:
            end_idx = idx
            break
        if not line.strip():
            continue
        if ":" not in line:
            raise HandoffError(f"Malformed handoff header line: {line!r}")
        key, value = line.split(":", 1)
        header[key.strip().lower()] = value.strip()
    if end_idx is None:
        raise HandoffError("Malformed handoff file: missing closing `---` header delimiter.")
    body = "\n".join(lines[end_idx + 1 :])
    return header, body


def _summary_from_header(
    header: dict[str, str],
    *,
    expected_id: str | None = None,
) -> HandoffSummary:
    raw_id = header.get("id", "")
    hid = validate_handoff_id(raw_id)
    if expected_id is not None and hid != expected_id:
        raise HandoffError(f"Handoff ID mismatch: expected {expected_id!r}, found {hid!r}.")
    created_at = header.get("created_at", "").strip()
    from_actor = header.get("from", "").strip()
    summary_text = header.get("summary", "").strip()
    if not created_at or not from_actor or not summary_text:
        raise HandoffError(f"Handoff {hid!r} is missing required header fields.")
    status = validate_handoff_status(header.get("status", ""))
    to_actor = header.get("to", "").strip() or None
    branch = header.get("branch", "").strip() or None
    head_commit = header.get("head_commit", "").strip() or None
    return HandoffSummary(
        handoff_id=hid,
        created_at=created_at,
        from_actor=from_actor,
        to_actor=to_actor,
        status=status,
        summary=summary_text,
        branch=branch,
        head_commit=head_commit,
    )


def parse_handoff_summary(text: str, *, expected_id: str | None = None) -> HandoffSummary:
    header, _ = _split_header_and_body(text)
    return _summary_from_header(header, expected_id=expected_id)


def _parse_bullet_lines(lines: list[str]) -> tuple[str, ...]:
    items: list[str] = []
    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("- "):
            item = stripped[2:].strip()
            if item:
                items.append(item)
        else:
            items.append(stripped)
    return tuple(items)


def parse_handoff_markdown(text: str, *, expected_id: str | None = None) -> Handoff:
    header, body = _split_header_and_body(text)
    summary = _summary_from_header(header, expected_id=expected_id)
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in body.split("\n"):
        if current == _SECTION_NOTES:
            sections[_SECTION_NOTES].append(line)
            continue
        stripped = line.strip()
        if stripped in (_SECTION_NEXT, _SECTION_REFS, _SECTION_NOTES):
            current = stripped
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(line)
    next_steps = _parse_bullet_lines(sections.get(_SECTION_NEXT, []))
    refs = _parse_bullet_lines(sections.get(_SECTION_REFS, []))
    notes = "\n".join(sections.get(_SECTION_NOTES, [])).strip()
    return Handoff(
        handoff_id=summary.handoff_id,
        created_at=summary.created_at,
        from_actor=summary.from_actor,
        to_actor=summary.to_actor,
        status=summary.status,
        summary=summary.summary,
        next_steps=next_steps,
        refs=refs,
        branch=summary.branch,
        head_commit=summary.head_commit,
        notes=notes,
    )
