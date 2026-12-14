"""Read the local HANDOFF.md and summarize it for status and chat startup."""

import os
import re
import stat
from pathlib import Path, PurePosixPath
from string import punctuation
from typing import TypedDict
from unicodedata import category

from sk8r.paths import PathError, resolve_inside

_FILE = PurePosixPath("HANDOFF.md")
_MAX_BYTES = 256 * 1024
_MAX_TITLES = 5
_TITLE_LENGTH = 100
_ISSUE = re.compile(r"## Issue [0-9]+:[ \t]*(.*)")
_SECTION = re.compile(r"##?[ \t]")


class Handoff(TypedDict):
    """JSON-ready facts about a nonempty handoff."""

    total: int
    left: int
    titles: list[str]
    new: bool


class HandoffError(ValueError):
    """The handoff could not be safely read."""


def _settled(status: str, result: str) -> bool:
    if not result.strip():
        return False
    words = status.casefold().split(maxsplit=1)
    word = words[0] if words else ""
    end = len(word)
    while end and (word[end - 1] in punctuation or category(word[end - 1]).startswith("P")):
        end -= 1
    return word[:end] in {"done", "dropped"}


def clean_line(raw: str, limit: int = _TITLE_LENGTH, *, empty: str = "(untitled)") -> str:
    """Reduce display text to one printable line of at most ``limit`` characters."""
    clean = "".join(char for char in raw if char.isprintable()).strip()
    if len(clean) > limit:
        return clean[: limit - 1] + "…"
    return clean or empty


def _summarize(raw: str) -> Handoff | None:
    if not raw.strip():
        return None
    facts: Handoff = {"total": 0, "left": 0, "titles": [], "new": False}
    title: str | None = None
    status = result = ""

    def count_issue() -> None:
        if title is None:
            return
        facts["total"] += 1
        if not _settled(status, result):
            facts["left"] += 1
            if len(facts["titles"]) < _MAX_TITLES:
                facts["titles"].append(clean_line(title))

    # Only a real newline starts another Markdown line. Strip CR from CRLF.
    for raw_line in raw.split("\n"):
        line = raw_line.removesuffix("\r")
        if match := _ISSUE.fullmatch(line):
            count_issue()
            title = match[1]
            status = result = ""
        elif _SECTION.match(line):  # Another section's Status and Result aren't this issue's.
            count_issue()
            title = None
        elif line.rstrip() == "**Reconciled:**":
            facts["new"] = True
        elif title is not None:
            if line.startswith("- **Status:**"):
                status = line.removeprefix("- **Status:**")
            elif line.startswith("- **Result:**"):
                result = line.removeprefix("- **Result:**")
    count_issue()
    return facts


def read_handoff(root: Path) -> Handoff | None:
    """Read a bounded UTF-8 working file, including when Git ignores it."""
    try:
        path = resolve_inside(root, _FILE)
        info = path.stat()
    except FileNotFoundError:
        return None
    except PathError as exc:
        raise HandoffError(str(exc)) from exc
    except (OSError, RuntimeError) as exc:
        raise HandoffError("could not resolve or inspect the file") from exc
    if not stat.S_ISREG(info.st_mode):
        raise HandoffError("expected a regular file")
    if info.st_size > _MAX_BYTES:
        raise HandoffError("file is larger than 256 KiB")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened):
                raise HandoffError("file changed while it was opened")
            data = stream.read(_MAX_BYTES + 1)
    except OSError as exc:
        raise HandoffError("could not read the file") from exc
    if len(data) > _MAX_BYTES:
        raise HandoffError("file is larger than 256 KiB")
    try:
        return _summarize(data.decode("utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise HandoffError("file is not valid UTF-8") from exc


def handoff_lines(facts: Handoff) -> list[str]:
    """Show the handoff summary and quote the remaining issue titles."""
    left, total = facts["left"], facts["total"]
    summary = f"{left} of {total} issues left." if total else "Read this handoff."
    if facts["new"]:
        summary += " New handoff. Compare it with the plan first."
    lines = [f"Handoff (HANDOFF.md): {summary}"]
    lines.extend(f'  Issue title from HANDOFF.md: "{title}"' for title in facts["titles"])
    if more := left - len(facts["titles"]):
        lines.append(f"  … and {more} more")
    return lines
