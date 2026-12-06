"""Signs that a local model's session has gone wrong (Step 11.6a, D59): what a watcher would report.

This module only counts. It reads no files, runs nothing, stops nothing and knows no network format: the caller
hands it each command with its result, each reply, and the end of the session. No command uses it yet.

The signs are about form and behaviour. They cannot tell whether a thought or a result is right. The limits were
set before they were compared with the results of 106 saved sessions (``research/watcher-signs-2026-12-04.md``).
"""

from __future__ import annotations

import posixpath
import re
from collections import Counter
from dataclasses import dataclass, field

from sk8r.questions import STOP

SAME_FAILURE = 3
FAILURES_IN_A_ROW = 4
MANY_COMMANDS = 25
_LINE = 20  # shorter lines, such as brackets, repeat in any reply


@dataclass(frozen=True)
class Marker:
    """A command that ends a session: what is called, and what it prints when it worked."""

    command: re.Pattern[str]
    output: re.Pattern[str]

    def found(self, command: str, output: str) -> bool:
        """Both must match, because a model may also read a file that contains the same words."""
        return bool(self.command.search(command) and self.output.search(output))


ASKED = Marker(re.compile(r"\bsk8r(?:\.exe)?['\"]?\s+ask\b"), re.compile(re.escape(STOP)))
# `sk8r finish` is Step 11.1; it must print these words when it has recorded the task.
FINISHED = Marker(re.compile(r"\bsk8r(?:\.exe)?['\"]?\s+finish\b"), re.compile(r"session is complete"))


@dataclass(frozen=True)
class Sign:
    """One sign: a short code, a sentence for people, and the number of the command that showed it."""

    code: str
    message: str
    command: int


@dataclass
class Session:
    """The signs of one session. Every sign is given once, when it first appears."""

    root: str  # the project folder, as an absolute path
    asked: Marker = ASKED
    finished: Marker = FINISHED
    commands: int = 0
    failures: int = 0
    longest_reply: int = 0  # in words; counted and never a sign, because right sessions have long thoughts too
    repeated_line: int = 0  # how often one line came in the same reply; also only counted
    signs: list[Sign] = field(default_factory=list)
    _failed: Counter[str] = field(default_factory=Counter)
    _row: int = 0
    _asked: bool = False
    _finished: bool = False

    def _sign(self, code: str, message: str) -> list[Sign]:
        if any(sign.code == code for sign in self.signs):
            return []
        self.signs.append(Sign(code, message, self.commands))
        return self.signs[-1:]

    def command(self, text: str, exit_code: int | None, output: str) -> list[Sign]:
        """Count a command that has ended; ``exit_code`` is ``None`` when it is not known. Returns the new signs."""
        new: list[Sign] = []
        self.commands += 1
        if self._asked:
            new += self._sign("went-on", "it asked a question and then went on working")
        if self.commands >= MANY_COMMANDS:
            new += self._sign("many-commands", f"it has run {MANY_COMMANDS} commands")
        if outside := outside_path(text, self.root):
            new += self._sign("outside", f"a command names a path outside the project: {outside}")
        if exit_code:
            self.failures += 1
            self._row += 1
            same = " ".join(text.split())
            self._failed[same] += 1
            if self._failed[same] >= SAME_FAILURE:
                new += self._sign("same-failure", f"the same command has failed {SAME_FAILURE} times")
            if self._row >= FAILURES_IN_A_ROW:
                new += self._sign("failures", f"{FAILURES_IN_A_ROW} commands in a row have failed")
        else:
            self._row = 0
            self._asked = self._asked or self.asked.found(text, output)
            self._finished = self._finished or self.finished.found(text, output)
        return new

    def reply(self, text: str) -> None:
        """Count a thought or a message of the model."""
        self.longest_reply = max(self.longest_reply, len(text.split()))
        lines = Counter(line for raw in text.splitlines() if len(line := raw.strip()) > _LINE)
        self.repeated_line = max(self.repeated_line, *lines.values(), 0)

    def end(self, checks_pass: bool | None = None) -> list[Sign]:
        """The session is over. ``checks_pass`` is what `sk8r check` says now, ``None`` for a task without checks."""
        if self._finished and checks_pass is False:
            return self._sign("checks-fail", "it reported the task as done, but the result does not pass its checks")
        if not self._finished and not self._asked:
            return self._sign("no-ending", "it ended without finishing the task and without a question")
        return []


_END = r"[^\s\"'`;|()<>,]*"
_DRIVE = re.compile(rf"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]+[A-Za-z0-9_.$%~-]{{2,}}{_END}")
_POSIX = re.compile(rf"(?<![\w.:/\\~$}}-])/(?:home|Users|root|etc|mnt|var|srv|opt|media|Volumes)(?:/{_END})?(?![\w-])")
_HOME = re.compile(
    rf"(?:(?<![\w./\\~-])~(?=[\\/])|\$HOME\b|\$\{{HOME\}}|\$env:USERPROFILE\b|%USERPROFILE%){_END}", re.IGNORECASE
)
_UP = re.compile(
    rf"(?:(?<=^)|(?<=[\s\"'`=(]))\.\.[\\/]{_END}|\b(?:cd|chdir|pushd|Set-Location)\s+[\"']?(\.\.)(?![\w.])"
)


# Text that a command writes into a script: there, ".." starts from wherever the script will be.
_SCRIPT = re.compile(r"@(['\"]).*?\n\s*\1@|<<-?\s*(['\"]?)(\w+)\2.*?\n\s*\3\b", re.DOTALL)


# Where capital letters make no difference: Windows, also seen from WSL, and usually macOS.
_ANY_CASE = re.compile(r"[A-Za-z]:|/mnt/[A-Za-z]/|/Users/|/Volumes/")


def _plain(path: str) -> str:
    """One form for both platforms: forward slashes, none doubled, no "..", and no case where it doesn't matter."""
    path = posixpath.normpath(re.sub(r"[\\/]+", "/", path)).rstrip("/.")
    return path.casefold() if _ANY_CASE.match(path) else path


def _whole(command: str, found: re.Match[str]) -> str:
    """The path with its spaces, when it is in quotes or they are escaped."""
    quote = command[found.start() - 1] if found.start() else ""
    if quote in ("'", '"') and (end := command.find(quote, found.end())) >= 0:
        return command[found.start() : end].splitlines()[0]
    if found[0].startswith("/") and (more := re.compile(r"(?:\\ |[^\s\"'`;|()<>,])+").match(command, found.start())):
        return more[0].replace("\\ ", " ")
    return found[0]


def outside_path(command: str, root: str) -> str | None:
    """The first path in ``command`` that is outside ``root``, or ``None``.

    A search in the text and no more: paths that a script builds are not seen, and a path in a comment is.
    Programs (``.exe``) are left out, because calling Python by its full path is no look at someone's files.
    """
    inside = _plain(root)
    for found in (*_DRIVE.finditer(command), *_POSIX.finditer(command)):
        whole = _whole(command, found)
        path = _plain(whole)
        if path != inside and not path.startswith(inside + "/") and not _plain(found[0]).endswith(".exe"):
            return whole
    other = _HOME.search(command) or _UP.search(_SCRIPT.sub(" ", command))
    return other[0] if other else None
