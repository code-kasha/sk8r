"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Grok 4.5
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from sk8r.core.errors import Sk8rError


class Moment(Enum):
    """When the AI tool called the hook."""

    BEFORE_TOOL = "before a tool runs"
    AFTER_TOOL = "after a tool ran"
    CHAT_START = "a chat starts"
    NOTHING_TO_DO = "an event that needs no answer"


@dataclass(frozen=True)
class Event:
    """One call from the AI tool, in sk8r's words.

    `tool` is the name of the tool the AI wants to use. `folder` is where the chat started, and
    `cwd` is the folder that relative paths start from. Set `edits_files` when the AI tool itself
    says that this call edits files. `payload` is the untouched input.
    """

    moment: Moment
    payload: dict[str, Any] = field(default_factory=dict)
    tool: str = ""
    folder: str = ""
    cwd: Path | None = None
    edits_files: bool = False


@dataclass(frozen=True)
class Reply:
    """What the hook program prints, and the exit code it ends with."""

    body: dict[str, Any] | None = None
    exit_code: int = 0
    error: str = ""


class Blocked(Sk8rError):
    """Raise this while reading an event to block the action with your own words."""


def find_moment(moments: dict[str, Moment], name: object) -> Moment:
    if not isinstance(name, str) or name not in moments:
        raise Sk8rError(f"unexpected hook event {name!r}")
    return moments[name]


def is_list_of(value: object, kind: Any) -> bool:
    return isinstance(value, (tuple, list)) and all(isinstance(item, kind) for item in value)
