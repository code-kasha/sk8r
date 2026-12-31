"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-29
Docs: src/sk8r/docs/code/core/records.md
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_ANSI_RE = re.compile(
    r"(?:\x1b\[|\x9b)[\x30-\x3f]*[\x20-\x2f]*[@-~]"
    r"|(?:\x1b\]|\x9d)(?:[^\x07\x1b\x9c]|\x1b(?!\\))*(?:\x07|\x1b\\|\x9c|$)"
    r"|(?:\x1b[PX^_]|[\x90\x98\x9e\x9f])(?:[^\x1b\x9c]|\x1b(?!\\))*(?:\x1b\\|\x9c|$)"
)
_BIDI_AND_ZW_RE = re.compile(r"[\u061c\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
_LINE_SEP_RE = re.compile(r"\r\n|[\r\n\u2028\u2029]")


def sanitize_display_text(text: str) -> str:
    cleaned = _LINE_SEP_RE.sub(" ", _BIDI_AND_ZW_RE.sub("", _ANSI_RE.sub("", text)))
    out: list[str] = []
    for ch in cleaned:
        code = ord(ch)
        if code < 32 or code == 127 or (0x80 <= code <= 0x9F):
            if ch == "\t":
                out.append(" ")
            continue
        out.append(ch)
    return "".join(out)


@dataclass(frozen=True)
class PulseWarning:
    code: str
    message: str


@dataclass(frozen=True)
class PulseState:
    found: bool
    state: str
    in_progress: tuple[str, ...]
    next_step: str | None
    warnings: tuple[PulseWarning, ...]
    visible_warnings: tuple[PulseWarning, ...]
    can_commit: bool = True

    def format_line(self) -> str:
        safe_next = sanitize_display_text(self.next_step) if self.next_step else "not set"
        progress_text = f"{len(self.in_progress)} in progress" if self.in_progress else "nothing in progress"
        mark = "♥" if self.state == "beating" else "·"
        return f"Pulse: {self.state} {mark} · {progress_text} · Next: {safe_next}"


@dataclass(frozen=True)
class LogEntry:
    record_id: str
    timestamp: str
    actor: str
    message: str
