"""`sk8r ask` and `sk8r answer`: a local model's questions, kept with the project (Step 11.5, D58).

A question is one file, ``.team/questions/0003.md``, in the working folder. `ask` creates it and `answer`
adds the answer; nothing else rewrites it, and the plan is never touched. The lead answers from a committed
file, which the answer names; otherwise the answer is the owner's. sk8r checks that the file exists, not
that it says so, and cannot prove who typed the command.
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sk8r.git import GitError, run_git_bytes
from sk8r.paths import PathError, resolve_inside, validate_relative
from sk8r.plan import job_code, task_title
from sk8r.safewrite import SafeWriteError, locked, read_regular, replace_file

if TYPE_CHECKING:
    from sk8r.config import Config
    from sk8r.plan import Plan, Task

FOLDER = ".team/questions"
MAX_CHARS = 2000
OWNER = "the owner"
STOP = "The session is over. Stop now."
# A billion records or events is implausible. Bound these fields before converting them to integers.
RECORD_NUMBER_DIGITS = 9
MAX_RECORD_NUMBER = 10**RECORD_NUMBER_DIGITS - 1
_RECORD_NUMBER = rf"[0-9]{{1,{RECORD_NUMBER_DIGITS}}}"
SEQUENCE_PATTERN = rf"[1-9][0-9]{{0,{RECORD_NUMBER_DIGITS - 1}}}"
_NAME = re.compile(r"[0-9]{4,}\.md")
_FILE = re.compile(
    rf"# Question (?P<number>{_RECORD_NUMBER})\n\n"
    r"- Task: (?P<title>[^\n]+)\n"
    rf"- Place: (?P<plan>[^\n]+):(?P<line>{_RECORD_NUMBER})\n"
    # A question from before jobs says "Asked by" and counts for no job; "Model" needs its job and number.
    r"(?:- Asked by: (?P<legacy>[^\n]+)\n"
    rf"|- Model: (?P<model>[^\n]+)\n- Job: (?P<job>[0-9a-f]{{12}})\n- Sequence: (?P<sequence>{SEQUENCE_PATTERN})\n)"
    r"- Asked on: (?P<asked>[^\n]+)\n\n"
    r"## Question\n\n(?P<question>[^\n]+)\n"
    r"(?:\n## Answer\n\n(?P<answer>[^\n]+)\n\n"
    r"- Source: (?P<source>[^\n]+)\n"
    rf"- Answered on: (?P<answered>[^\n]+)\n(?:- Answer sequence: (?P<answer_sequence>{SEQUENCE_PATTERN})\n)?)?\n*"
)


class QuestionError(ValueError):
    """The question cannot be asked or answered; nothing was written."""


@dataclass(frozen=True)
class Question:
    """One question file; ``answer`` and ``source`` are ``None`` while it is open."""

    number: int
    title: str
    plan: str
    line: int
    model: str
    asked: str
    question: str
    answer: str | None = None
    source: str | None = None
    answered: str | None = None

    job: str | None = None
    sequence: int = 0
    answer_sequence: int = 0

    def render(self) -> bytes:
        """The file's content, as :func:`parse_question` reads it."""
        identity = (
            f"- Model: {self.model}\n- Job: {self.job}\n- Sequence: {self.sequence}"
            if self.job
            else f"- Asked by: {self.model}"
        )
        text = (
            f"# Question {self.number}\n\n- Task: {self.title}\n- Place: {self.plan}:{self.line}\n"
            f"{identity}\n- Asked on: {self.asked}\n\n## Question\n\n{self.question}\n"
        )
        if self.answer is not None:
            text += f"\n## Answer\n\n{self.answer}\n\n- Source: {self.source}\n- Answered on: {self.answered}\n"
            if self.answer_sequence:
                text += f"- Answer sequence: {self.answer_sequence}\n"
        return text.encode()


def parse_question(raw: bytes) -> Question:
    """Read a question file; ``QuestionError`` when it does not have the format."""
    try:
        found = _FILE.fullmatch(raw.decode("utf-8-sig").replace("\r\n", "\n"))
    except UnicodeDecodeError:
        found = None
    if found is None:
        raise QuestionError("it does not have the form that sk8r ask and sk8r answer write")
    values: dict[str, Any] = found.groupdict()
    legacy = values.pop("legacy")
    values["model"] = values["model"] or legacy
    for key in ("number", "line", "sequence", "answer_sequence"):
        values[key] = int(values[key] or 0)
    if values["job"] and values["answer"] and values["answer_sequence"] <= values["sequence"]:
        raise QuestionError("the answer is missing a sequence after the question's")
    if not values["job"] and values["answer_sequence"]:
        raise QuestionError("an answer sequence needs the question's job")
    return Question(**values)


@dataclass(frozen=True)
class Questions:
    """The question files of a folder: the readable ones by number, and what is wrong with the others."""

    items: tuple[Question, ...]
    invalid: tuple[tuple[str, str], ...]
    last: int  # the highest number in use, readable or not

    @property
    def open(self) -> tuple[Question, ...]:
        """Those without an answer."""
        return tuple(item for item in self.items if item.answer is None)


def team_folder(root: Path, name: str = FOLDER) -> Path:
    """A folder in ``.team``, which need not exist; links are refused."""
    path = root
    for part in name.split("/"):
        path = path / part
        if path.is_symlink() or (path.exists() and path.resolve() != path.parent.resolve() / part):
            raise QuestionError(f"{path} is a link; sk8r does not write through links")
    return path


def read_questions(root: Path) -> Questions:
    """Read every question file in the working folder; a folder that is not there has none."""
    folder = team_folder(root)
    try:
        paths = sorted(folder.iterdir())
    except FileNotFoundError:
        return Questions((), (), 0)
    items, invalid, last = [], [], 0
    for path in paths:
        if not _NAME.fullmatch(path.name):
            continue
        last = max(last, int(path.stem))
        try:
            item = parse_question(read_regular(path) or b"")
            if item.number != int(path.stem):
                raise QuestionError(f"it says it is question {item.number}")
            items.append(item)
        except (QuestionError, SafeWriteError) as exc:
            invalid.append((f"{FOLDER}/{path.name}", str(exc)))
    return Questions(tuple(sorted(items, key=lambda item: item.number)), tuple(invalid), last)


def need_own_title(plan: Plan, plan_path: str, task: Task) -> None:
    """Refuse a local model's task whose title another task has too."""
    others = [str(t.line) for t in plan.tasks if t.line != task.line and task_title(t) == task_title(task)]
    if others:
        raise QuestionError(
            f"the task at {plan_path}:{task.line} has the same title as the one at line {', '.join(others)}, so questions "
            "and results cannot be matched. Only the lead can correct that, by renaming one of them and committing the plan"
        )


def one_line(text: str, what: str) -> str:
    """A model's words as one line without control characters; refuse an empty or very long text."""
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    if not text:
        raise QuestionError(f"the {what} is empty")
    if len(text) > MAX_CHARS:
        raise QuestionError(f"the {what} has {len(text)} characters; {MAX_CHARS} are allowed")
    return text


def task_ref(plan_path: str, line: int) -> str:
    """A task as a printed command names it; the line alone when a shell would split or change the plan's name."""
    return f"{plan_path}:{line}" if re.fullmatch(r"[\w.][\w./-]*", plan_path) else str(line)


def ask(root: Path, config: Config, plan: Plan, plan_path: str, task: Task, text: str) -> tuple[Question, bool]:
    """Save a question about ``task``.

    Returns:
        The question now open for the task, and whether it is the one just asked. Another open question is
        kept and the new one is not saved.
    """
    from sk8r.taskcheck import uses_checks

    if not uses_checks(config, task.assignee):
        raise QuestionError(
            f"questions are for local models, and {task.assignee or 'nobody'} is assigned; "
            "a local model has local = true in its [teammates] table"
        )
    if task.completed:
        raise QuestionError(f"the task at {plan_path}:{task.line} is already ticked off")
    need_own_title(plan, plan_path, task)
    text = one_line(text, "question")
    if text.casefold() == "your question":
        raise QuestionError("replace the example words with your own question")
    with locked(root):
        return _ask(root, config, plan_path, task, text)


def _ask(root: Path, config: Config, plan_path: str, task: Task, text: str) -> tuple[Question, bool]:
    from sk8r.jobs import Records

    records = Records.read(root, config)
    job = job_code(task)
    history = records.history(job, str(task.assignee))
    waiting = history.waiting
    if waiting is not None:
        return waiting, waiting.question == text
    if records.questions.last >= MAX_RECORD_NUMBER:
        raise QuestionError(f"the project has reached the question number limit of {MAX_RECORD_NUMBER}")
    item = Question(
        number=records.questions.last + 1,
        title=task_title(task),
        plan=plan_path,
        line=task.line,
        model=str(task.assignee),
        asked=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        job=job,
        sequence=history.next_sequence,
        question=text,
    )
    folder = team_folder(root)
    folder.mkdir(parents=True, exist_ok=True)
    replace_file(folder / f"{item.number:04}.md", None, item.render())
    return item, True


def check_source(root: Path, raw: str) -> str:
    """The source as the answer records it: a committed file of the project, perhaps with a line."""
    raw = raw.strip()
    path, line = raw, None
    if found := re.fullmatch(r"(.+):([0-9]+)", raw):
        path, line = found[1], int(found[2])
    try:
        relative = validate_relative(path)
        resolve_inside(root, relative)
    except PathError as exc:
        raise QuestionError(f"the source {path!r} {exc}") from exc
    if relative.as_posix().startswith(f"{FOLDER}/"):
        raise QuestionError("a question file cannot be the source of an answer")
    try:
        entry = run_git_bytes(["ls-tree", "-z", "HEAD", "--", f":(literal){relative}"], root)
        if not entry.startswith(b"100"):  # 100644 or 100755; a link (120000) holds only the name of another file
            raise QuestionError(f"the source {relative} is not a committed file of this project, or it is a link")
        content = run_git_bytes(["show", f"HEAD:{relative}"], root)
    except GitError as exc:
        raise QuestionError(f"the source {relative} cannot be read from the last commit: {exc}") from exc
    if line is not None and not 1 <= line <= len(content.splitlines()):
        raise QuestionError(f"the source {relative} has {len(content.splitlines())} lines, so there is no line {line}")
    return f"{relative}:{line}" if line is not None else str(relative)


def answer(root: Path, number: int, text: str, source: str | None) -> Question:
    """Add the answer to question ``number``; ``source`` is a file of the project, or ``None`` for the owner."""
    with locked(root):
        return _answer(root, number, text, source)


def _answer(root: Path, number: int, text: str, source: str | None) -> Question:
    questions = read_questions(root)
    item = next((q for q in questions.items if q.number == number), None)
    if item is None:
        broken = next((why for name, why in questions.invalid if name == f"{FOLDER}/{number:04}.md"), None)
        if broken:
            raise QuestionError(f"question {number} cannot be read: {broken}")
        waiting = ", ".join(str(q.number) for q in questions.open) or "none"
        raise QuestionError(f"there is no question {number} (waiting for an answer: {waiting})")
    if item.answer is not None:
        raise QuestionError(f"question {number} already has an answer: {item.answer}")
    text = one_line(text, "answer")
    where = OWNER if source is None else check_source(root, source)
    from sk8r.jobs import Records
    from sk8r.status import gather_snapshot

    sequence = 0
    if item.job:
        config = gather_snapshot(root, committed_only=True).config
        sequence = Records.read(root, config).history(item.job, item.model).next_sequence
    done = replace(
        item, answer=text, source=where, answered=datetime.now().strftime("%Y-%m-%d %H:%M:%S"), answer_sequence=sequence
    )
    path = team_folder(root) / f"{number:04}.md"
    old = read_regular(path)
    if old is None or parse_question(old) != item:
        raise QuestionError(f"{path.name} changed while sk8r was working; run the command again")
    replace_file(path, old, done.render())
    return done


def brief_text(plan_path: str, task: Task, items: tuple[Question, ...], local: bool) -> tuple[str, str]:
    """For the brief: the notice that a question is open, and the answers so far; how to ask for a ``local`` model."""
    waiting = [item for item in items if item.answer is None]
    notice = "".join(
        f"Question {item.number} about this task has no answer yet: {item.question}\n"
        "Do not start this task before it is answered.\n\n"
        for item in waiting
    )
    answered = [item for item in items if item.answer is not None]
    text = ""
    if answered:
        text = "\nQuestions about this task that are answered:" + "".join(
            f"\n- {item.question}\n  Answer: {item.answer} (from {item.source})" for item in answered
        )
    if local and not task.completed:
        text += (
            "\nIf a fact you need is missing or unclear, do not guess. Ask for everything you need in one question, then stop:\n"
            f'`sk8r ask {task_ref(plan_path, task.line)} "your question"`\n'
            "`sk8r` is an installed command; run it in the project folder and do not look for its files."
        )
    return notice, text


def status_lines(facts: dict[str, Any]) -> list[str]:
    """The open questions as `sk8r status` prints them."""
    lines = ["Waiting for an answer:"] if facts["open"] else []
    for item in facts["open"]:
        place = f"{item['plan']}:{item['line']} " if item["line"] else ""
        lines += [
            f"  Question {item['number']}: {place}{item['task']} | {item['asked_by']} | {item['asked_on']}",
            f"    {item['question']}",
        ]
    return lines


def ask_command(args: argparse.Namespace) -> int:
    """``sk8r ask``: save one question and tell the model to stop; exit 0 only when it is saved."""
    from sk8r.brief import BriefError, find_task
    from sk8r.config import ConfigError
    from sk8r.plan import parse_plan
    from sk8r.status import gather_snapshot

    try:
        snapshot = gather_snapshot(args.project or Path.cwd(), committed_only=True)
        plan_path = snapshot.data["source"]["plan"]
        plan = parse_plan(snapshot.plan_text, snapshot.config)
        task = find_task(plan, plan_path, args.task)
        item, saved = ask(snapshot.root, snapshot.config, plan, plan_path, task, " ".join(args.question))
    except (BriefError, QuestionError) as exc:
        print(f"sk8r: {exc}. The question was not saved.", file=sys.stderr)
        return 1
    except (GitError, ConfigError, PathError, SafeWriteError, OSError, ValueError) as exc:
        print(f"sk8r: the question was not saved: {exc}", file=sys.stderr)
        return 1
    if not saved:
        print(f"Question {item.number} is still waiting for its answer, so this one was not saved. {STOP}")
        return 1
    print(f"Saved as question {item.number}. The answer comes in a new session. {STOP}")
    return 0


def answer_command(args: argparse.Namespace) -> int:
    """``sk8r answer``: add the answer and say what to do next."""
    from sk8r.config import ConfigError
    from sk8r.git import find_root

    try:
        root = find_root(args.project or Path.cwd())
        item = answer(root, args.number, " ".join(args.answer), None if args.from_owner else args.source)
    except (ConfigError, GitError, ValueError, SafeWriteError, OSError) as exc:
        print(f"sk8r: {exc}. Nothing written.", file=sys.stderr)
        return 1
    print(f"Question {item.number}: {item.question}\nAnswer: {item.answer} (from {item.source})")
    print(f"Saved in {FOLDER}/{item.number:04}.md. Commit it, and start a new session with `sk8r brief`.")
    print(f"Add the fact to the task {item.title!r} in {item.plan} too, so that nobody has to ask again.")
    return 0
