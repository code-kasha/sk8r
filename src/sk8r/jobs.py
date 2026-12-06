"""Read job histories shared by brief, ask, answer, finish and status. Only writers allocate sequence numbers, under lock."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sk8r.git import GitError, PrivateLinkError, private_path
from sk8r.questions import (
    FOLDER,
    MAX_RECORD_NUMBER,
    RECORD_NUMBER_DIGITS,
    SEQUENCE_PATTERN,
    Question,
    QuestionError,
    Questions,
    read_questions,
    team_folder,
)
from sk8r.safewrite import SafeWriteError, read_regular

if TYPE_CHECKING:
    from sk8r.config import Config

LOGS = ".team/logs"
_REPORT = re.compile(
    r"^## [0-9]+\. (?P<time>[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}): (?P<title>[^\n]+)\n\n"
    r"- Reported as: done\n"
    r"- Model: (?P<model>[^\n]+)\n"
    r"- Task: [^\n]+:[0-9]+\n"
    rf"- Job: (?P<job>[0-9a-f]{{12}})\n- Sequence: (?P<sequence>{SEQUENCE_PATTERN})\n"
    r"(?P<results>(?:- Result: [^\n]+ \(sha256 [0-9a-f]{12}\)\n)+)"
    r"(?:- Also new or changed: (?P<other>[^\n]+)\n)?"
    r"- What was done: (?P<text>[^\n]+)$",
    re.MULTILINE,
)
_RESULT = re.compile(r"- Result: ([^\n]+) \(sha256 ([0-9a-f]{12})\)")
_NUMBERED = re.compile(r"^- (?:Job|Sequence):", re.MULTILINE)
_ENTRY_NUMBER = re.compile(r"^## ([0-9]+)\. ", re.MULTILINE)


class JobError(ValueError):
    """The job records cannot establish which event came last."""


@dataclass(frozen=True)
class Report:
    """A task that a model reported as done in its log."""

    model: str
    log: str
    time: str
    title: str
    results: tuple[tuple[str, str], ...]  # each file with the start of its SHA-256
    other: str
    text: str
    job: str
    sequence: int


def log_name(config: Config, model: str) -> str:
    """The path of a model's own log."""
    found = config.teammate(model)
    if found is None:
        raise JobError(f"{model} is not in [teammates]")
    return f"{LOGS}/{found[1].log_file(found[0])}"


def quoted(name: str) -> str:
    """A file name on one line: as it is, or like a JSON text when it has line breaks or other such characters."""
    return name if name.isprintable() and not name.startswith('"') else json.dumps(name)


def _unquoted(name: str) -> str:
    try:
        return str(json.loads(name)) if name.startswith('"') else name
    except ValueError:
        return name


def last_log_number(log: str) -> int:
    """Read the highest entry number, including older entries without job fields."""
    last = 0
    for found in _ENTRY_NUMBER.finditer(log):
        number = found[1]
        if len(number) > RECORD_NUMBER_DIGITS:
            raise JobError(f"a log entry number has more than {RECORD_NUMBER_DIGITS} digits")
        last = max(last, int(number))
    return last


def read_reports(root: Path, config: Config) -> tuple[list[Report], list[str]]:
    """Every task reported as done in the local models' logs of the working folder, and what cannot be read."""
    reports: list[Report] = []
    problems: list[str] = []
    for key, mate in config.teammates.items():
        if not mate.local:
            continue
        name = log_name(config, mate.identifier(key))
        try:
            raw = read_regular(team_folder(root, LOGS) / Path(name).name) or b""
            text = raw.decode("utf-8-sig").replace("\r\n", "\n")
            last_log_number(text)
        except UnicodeDecodeError:
            problems.append(f"{name} cannot be read: it is not UTF-8 text")
            continue
        except (SafeWriteError, QuestionError, JobError, OSError) as exc:
            problems.append(f"{name} cannot be read: {exc}")
            continue
        found_all = list(_REPORT.finditer(text))
        if any(not any(m.start() <= line.start() < m.end() for m in found_all) for line in _NUMBERED.finditer(text)):
            # A report from before jobs has neither line and counts for none; one line alone is a damaged entry.
            problems.append(f"{name} cannot be read: an entry has a Job or Sequence line but not the form of a report")
            continue
        for found in found_all:
            results = tuple((_unquoted(m[1]), m[2]) for m in _RESULT.finditer(found["results"]))
            reports.append(
                Report(
                    found["model"],  # not the teammate's: its table may have had another model then
                    name,
                    found["time"],
                    found["title"],
                    results,
                    found["other"] or "",
                    found["text"],
                    found["job"],
                    int(found["sequence"]),
                )
            )
    return reports, problems


def notes_path(root: Path) -> Path:
    """The file with the notes in Git's own folder; a linked folder there is refused, because it may lead anywhere."""
    return private_path(root, "briefs.json")


def read_notes(root: Path) -> list[dict[str, Any]]:
    """The tasks that were given out on this computer; a damaged file has none."""
    try:
        notes = json.loads(read_regular(notes_path(root)) or b"[]")
        return [
            note
            for note in notes
            if isinstance(note, dict)
            and isinstance(note.get("job"), str)
            and re.fullmatch(r"[0-9a-f]{12}", note["job"])
            and type(note.get("sequence")) is int
            and note["sequence"] > 0
            and isinstance(note["model"], str)
            and isinstance(note["time"], str)
            and isinstance(note["files"], dict)
            and isinstance(note["first"], dict)
            and isinstance(note["head"], str)
        ]
    except PrivateLinkError:
        raise
    except (GitError, SafeWriteError, OSError, ValueError, KeyError, TypeError):
        return []


@dataclass(frozen=True)
class History:
    """Events in one job, matched by their own model; all recorded numbers reserve a place in the sequence."""

    last_sequence: int
    latest: Report | Question | dict[str, Any] | None
    note: dict[str, Any]
    reports: list[Report]
    questions: list[Question]

    @property
    def next_sequence(self) -> int:
        """Allocate the next sequence number without creating an unreadable record."""
        if self.last_sequence >= MAX_RECORD_NUMBER:
            raise JobError(f"this job has reached the sequence limit of {MAX_RECORD_NUMBER}")
        return self.last_sequence + 1

    @property
    def waiting(self) -> Question | None:
        """The latest open question of this job, whatever came after it.

        Notes of `sk8r brief` are kept in Git's folder for every branch, but questions are per branch,
        so a brief given where the question was answered may outrank it where it is still open.
        """
        open_ = [item for item in self.questions if item.answer is None]
        return max(open_, key=lambda item: item.sequence) if open_ else None


@dataclass(frozen=True)
class Records:
    """One reading of the notes, logs and questions, including any files that made that reading incomplete."""

    notes: list[dict[str, Any]]
    reports: list[Report]
    questions: Questions
    problems: list[tuple[str, str]]

    @classmethod
    def read(cls, root: Path, config: Config) -> Records:
        """Read each source once; a missing file is normal and an unreadable log or question is reported."""
        reports, unread = read_reports(root, config)
        problems = [("log-invalid", message) for message in unread]
        try:
            questions = read_questions(root)
        except (QuestionError, OSError) as exc:
            questions = Questions((), ((FOLDER, str(exc)),), 0)
        problems.extend(("question-invalid", f"{name} cannot be read: {why}") for name, why in questions.invalid)
        try:
            notes = read_notes(root)
        except PrivateLinkError as exc:
            notes = []
            problems.append(("notes-unread", str(exc)))
        return cls(notes, reports, questions, problems)

    def history(self, job: str, model: str) -> History:
        """Select the latest event by sequence. An incomplete or tied history cannot authorize a result."""
        if self.problems:
            raise JobError(
                f"{self.problems[0][1]}; sk8r cannot tell the state of this job. Only the lead can correct that. Stop now."
            )
        events: dict[int, Report | Question | dict[str, Any]] = {}
        numbers: dict[int, tuple[str, set[int]] | None] = {}

        def record(number: int, owner: str, value: Report | Question | dict[str, Any]) -> None:
            # Only the asks can share a position after a merge. Answers still have their own positions.
            question_number = value.number if isinstance(value, Question) and number == value.sequence else None
            if number in numbers:
                previous = numbers[number]
                if (
                    question_number is None
                    or previous is None
                    or previous[0] != owner
                    or question_number in previous[1]
                ):
                    raise JobError(
                        f"job {job} has more than one record with sequence {number}; sk8r cannot tell the state of this job"
                    )
                previous[1].add(question_number)
            else:
                numbers[number] = (owner, {question_number}) if question_number is not None else None
            if owner == model:
                events[number] = value

        note = {}
        for n in self.notes:
            if n["job"] == job:
                record(n["sequence"], n["model"], n)
                if n["model"] == model and n["sequence"] > note.get("sequence", 0):
                    note = n
        reports = []
        for report in self.reports:
            if report.job == job:
                record(report.sequence, report.model, report)
                if report.model == model:
                    reports.append(report)
        questions = []
        for item in self.questions.items:
            if item.job == job:
                record(item.sequence, item.model, item)
                if item.answer_sequence:
                    record(item.answer_sequence, item.model, item)
                if item.model == model:
                    questions.append(item)
        latest = events[max(events)] if events else None
        return History(max(numbers, default=0), latest, note, reports, questions)
