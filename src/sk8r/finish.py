"""`sk8r finish <task>`: the one last command of a local model's session (Step 11.1a).

It looks at the result, refuses with one clear next step, or adds an entry to the model's own log,
``.team/logs/<name>.md``. The plan is never touched: the lead looks at the result, commits it and ticks the task.
sk8r stops no program and restores no file.

`sk8r brief` notes in ``.git/sk8r/briefs.json``, only on this computer, when it gave out a local model's task and
which files had changes by then. So `sk8r status` can show a task without any result, and `finish` does not blame
the model for someone else's change or take a file that was there before for its result.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from sk8r.git import GitError, run_git, run_git_bytes
from sk8r.jobs import LOGS, History, JobError, Records, Report, last_log_number, log_name, notes_path, quoted
from sk8r.paths import PathError
from sk8r.patterns import matches_any
from sk8r.plan import job_code, task_title
from sk8r.questions import FOLDER as QUESTIONS
from sk8r.questions import (
    MAX_RECORD_NUMBER,
    STOP,
    Question,
    QuestionError,
    need_own_title,
    one_line,
    task_ref,
    team_folder,
)
from sk8r.safewrite import LOCK, SafeWriteError, locked, read_regular, replace_file
from sk8r.taskcheck import CheckError, check_task, reader, run_check, split_notes, uses_checks

if TYPE_CHECKING:
    from sk8r.config import Config
    from sk8r.plan import Plan, Task
    from sk8r.status import Snapshot

COMPLETE = "The session is complete. Reply with one sentence and stop."
_SHOWN_LINES = 10
_SHOWN_FILES = 3


class FinishError(ValueError):
    """The task is not finished; nothing was written."""


def digest(path: Path) -> str:
    """The SHA-256 of a file, or an empty string when it is gone, no file or cannot be read.

    A link is not followed: its code is made from where it points.
    """
    try:
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            return hashlib.sha256(b"link " + os.fsencode(os.readlink(path))).hexdigest()
        if not stat.S_ISREG(mode):  # opening a pipe would wait for ever
            return ""
        with path.open("rb") as handle:
            return hashlib.file_digest(handle, "sha256").hexdigest()
    except OSError:
        return ""


def changes(root: Path) -> dict[str, bool]:
    """Every file that is not as in the last commit, and whether it is new."""
    raw = run_git_bytes(
        ["--no-optional-locks", "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all"], root
    )
    entries = [entry.decode("utf-8", errors="surrogateescape") for entry in raw.split(b"\0") if entry]
    return {entry[3:]: entry[:2] == "??" or entry[0] == "A" for entry in entries if entry[3:] != LOCK}


def _head(root: Path) -> str:
    """The last commit, or an empty string before the first."""
    try:
        return run_git(["rev-parse", "--verify", "--quiet", "HEAD"], root).strip()
    except GitError:
        return ""


def _committed_since(root: Path, commit: str) -> set[str]:
    """The files that commits changed after ``commit``."""
    if not commit:
        return set()
    try:
        raw = run_git_bytes(["diff", "--name-only", "--no-renames", "-z", commit, "HEAD", "--"], root)
    except GitError:
        return set()
    return {name.decode("utf-8", errors="surrogateescape") for name in raw.split(b"\0") if name}


def brief_questions(root: Path, config: Config, task: Task) -> tuple[tuple[Question, ...], str]:
    """Read this job and, if it can start, record the brief in the same lock. Note-write failure still allows the brief."""
    code = job_code(task)

    def read() -> tuple[Records, History, tuple[Question, ...], str]:
        records = Records.read(root, config)
        # A brief can still show the project's questions. Only a complete history can allocate a sequence number.
        note_error = next((why for code, why in records.problems if code == "notes-unread"), "")
        if note_error:
            records = replace(records, problems=[p for p in records.problems if p[0] != "notes-unread"])
        history = records.history(code, str(task.assignee))
        items = tuple(q for q in history.questions if q.answer is not None or q == history.waiting)
        return records, history, items, note_error

    try:
        with locked(root):
            records, history, items, note_error = read()
            if note_error:
                return items, note_error
            if history.waiting or task.completed:
                return items, ""
            try:
                _note_brief(root, task, records, history)
            except (GitError, SafeWriteError, OSError, ValueError) as exc:
                return items, str(exc)
            return items, ""
    except (SafeWriteError, OSError) as exc:
        # A sandbox may allow reading the project but not creating the lock.
        _, _, items, note_error = read()
        return items, note_error or str(exc)


def _note_brief(root: Path, task: Task, records: Records, history: History) -> None:
    code = job_code(task)
    path = notes_path(root)
    old = read_regular(path)
    files = {name: digest(root / name) for name in changes(root)}
    first = history.note.get("first", files)
    kept = [note for note in records.notes if note["job"] != code]
    new = {
        "job": code,
        "sequence": history.next_sequence,
        "model": str(task.assignee),
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "head": _head(root),
        "files": files,
        "first": first,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    replace_file(path, old, (json.dumps([*kept, new], indent=2) + "\n").encode())


def _ask(plan_path: str, task: Task) -> str:
    return f'`sk8r ask {task_ref(plan_path, task.line)} "your question"`'


def _problem(root: Path, name: str) -> str:
    """Why ``name`` cannot be a result: one is a file with content in the project's folder itself."""
    path = root / name
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return "it is a link or no regular file"
        if not path.parent.resolve().is_relative_to(root.resolve()):
            return "its folder is a link that leads out of the project"
        with path.open("rb") as handle:
            while chunk := handle.read(65536):
                if chunk.strip():
                    return ""
        return "it is empty"
    except OSError as exc:
        return f"it cannot be read: {exc}"


def _checked(root: Path, config: Config, task: Task, plan_path: str) -> tuple[dict[str, str], dict[str, str]]:
    """The files that the task's checks name, when all pass, and the files they were compared with.

    Each has the SHA-256 of the bytes that were checked.
    """
    _, checks, _ = split_notes(task.notes)
    read = reader(root)
    try:
        tested = check_task(config, task, read)
    except CheckError as exc:
        raise FinishError(f"{exc}. Only the lead can correct that. Tell them with {_ask(plan_path, task)}") from exc
    failed = [result for result in tested if not result["passed"]]
    if failed:
        listed = "".join(f"\n  FAIL  {result['wanted']}\n        {result['problem']}" for result in failed)
        raise FinishError(
            f"{len(failed)} of {len(tested)} checks failed.{listed}\n"
            f"Correct the result, then run this command again. If you miss a fact, ask: {_ask(plan_path, task)}"
        )
    results = {}
    for path in dict.fromkeys(check.path for check in checks):
        if problem := _problem(root, str(path)):
            raise FinishError(
                f"{path} cannot be the result: {problem}. Save it as a regular file, then run this again."
            )
        results[str(path)] = hashlib.sha256(read(path)[0]).hexdigest()
    sources = {check.source for check in checks if check.source is not None}
    return results, {str(path): hashlib.sha256(read(path)[0]).hexdigest() for path in sources}


def _saved(
    root: Path, config: Config, task: Task, plan_path: str, dirty: dict[str, bool], now: dict[str, str], note: Any
) -> dict[str, str]:
    """The results of a task without checks: files with content that were created or changed since it was given out.

    That means for the first time to this model: an earlier session may have saved the result and ended without this command.
    """
    if not note:
        raise FinishError(
            "sk8r has no note of when this task was given out, so it cannot tell which files are its result. Only the lead "
            "can correct that, with a check: line in the task, or by running sk8r brief for it before the work starts. "
            f"Tell them with {_ask(plan_path, task)}"
        )
    found = config.teammate(str(task.assignee))
    allowed = (*(found[1].may_create if found else ()), *task.may_create)
    shared = (*config.records(), "sk8r.toml", ".team/**")
    own = {name: new for name, new in dirty.items() if not matches_any(shared, name) and not _problem(root, name)}
    first = note["first"]
    results = [n for n, new in own.items() if first.get(n) != now[n] and (not new or matches_any(allowed, n))]
    if not results:
        where = f" New files belong in {', '.join(allowed)}." if allowed else ""
        raise FinishError(
            f"no result is saved: no file with content was created or changed for this task.{where} "
            "Save it, then run this again."
        )
    return {name: now[name] for name in results}


def _names(names: list[str]) -> str:
    more = f" and {len(names) - 20} more" if len(names) > 20 else ""
    return ", ".join(quoted(name) for name in names[:20]) + more


def _shown(root: Path, name: str) -> str:
    """A result file's first lines, so that the model and the reader see what was really saved."""
    shown, breaks, rest = [""] * _SHOWN_LINES, 0, ""
    try:
        with (root / name).open(encoding="utf-8-sig") as handle:
            while chunk := handle.read(65536):
                for number, part in enumerate(chunk.split("\n")):
                    breaks += number > 0
                    rest = part if number else rest or part
                    if breaks < _SHOWN_LINES:
                        shown[breaks] += part[: 200 - len(shown[breaks])]
    except (OSError, UnicodeDecodeError):
        return f"{quoted(name)} is saved."
    total = breaks + bool(rest)
    lines = ["  " + "".join(c if c.isprintable() else " " for c in line).rstrip() for line in shown[:total]]
    if total > _SHOWN_LINES:
        lines.append(f"  ... and {total - _SHOWN_LINES} more")
    return "\n".join([f"{quoted(name)} is saved ({total} line{'' if total == 1 else 's'}):", *lines])


def finish(root: Path, config: Config, plan: Plan, plan_path: str, task: Task, text: str) -> str:
    """Check the result and add the entry; returns what to print.

    Raises:
        FinishError: with the next step for the model. Nothing was written.
    """
    if not uses_checks(config, task.assignee):
        raise FinishError(
            f"this command is for local models, and {task.assignee or 'nobody'} is assigned; "
            "a local model has local = true in its [teammates] table"
        )
    if task.completed:
        raise FinishError(f"the task at {plan_path}:{task.line} is already ticked off. {STOP}")
    try:
        need_own_title(plan, plan_path, task)
    except QuestionError as exc:
        raise FinishError(f"{exc}. {STOP}") from exc
    with locked(root):
        return _finish(root, config, plan_path, task, text)


def _finish(root: Path, config: Config, plan_path: str, task: Task, text: str) -> str:
    job = job_code(task)
    history = Records.read(root, config).history(job, str(task.assignee))
    waiting = history.waiting
    if waiting is not None:
        raise FinishError(f"question {waiting.number} about this task has no answer yet. {STOP}")
    text = one_line(text, "description of what you did")
    if text.casefold() in ("what you did", "what you did, in one or two sentences"):
        raise FinishError("replace the example words with what you did, then run this again")
    model = str(task.assignee)
    own = log_name(config, model)
    folder = team_folder(root, LOGS)
    title = task_title(task)
    note = history.note
    before: dict[str, str] = note.get("files", {})
    dirty = changes(root)
    now = {name: digest(root / name) for name in dirty}
    changed = [name for name in dirty if before.get(name) != now[name]]
    # A file that had changes at the brief and has none now: the lead committed it, or someone undid the changes.
    gone = [name for name in before if name not in dirty and before[name] != digest(root / name)]
    if gone:
        committed = _committed_since(root, note.get("head", ""))
        changed += [name for name in gone if name not in committed]
    _, checks, problems = split_notes(task.notes)
    sources: dict[str, str] = {}
    if checks or problems:
        results, sources = _checked(root, config, task, plan_path)
    else:
        results = _saved(root, config, task, plan_path, dirty, now, note)
    shared = (*config.records(), "sk8r.toml", f"{LOGS}/**")
    touched = [name for name in changed if matches_any(shared, name) and name != own]
    if touched:
        raise FinishError(
            f"these files belong to the lead and are not as they were: {_names(touched)}. If you changed them, undo "
            "only your own changes, then run this again. If you did not, change nothing and say so with "
            + _ask(plan_path, task)
        )
    other = [name for name in changed if name not in (*results, own) and not name.startswith(f"{QUESTIONS}/")]
    digests = tuple((name, value[:12]) for name, value in results.items())
    path = folder / Path(own).name
    old = read_regular(path)
    try:
        log = (old or b"").decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise FinishError(
            f"{own} is not UTF-8 text; the lead must correct it. Say so with {_ask(plan_path, task)}"
        ) from exc
    moved = [name for name, value in results.items() if digest(root / name) != value]
    again = reader(root)
    moved += [n for n, value in sources.items() if hashlib.sha256(again(PurePosixPath(n))[0]).hexdigest() != value]
    if moved:
        raise FinishError(
            f"{_names(moved)} changed while sk8r was looking at it. If a program of yours still writes there, wait "
            "until it has ended. Then run this again."
        )
    if isinstance(history.latest, Report) and dict(history.latest.results) == dict(digests):
        return f"This result is already reported as done. {COMPLETE}"
    found = config.teammate(model)
    heading = (
        f"# Work log: {found[1].display_name if found else model} ({model})\n\nEntries are added and never changed.\n"
    )
    number = last_log_number(log.replace("\r\n", "\n")) + 1
    if number > MAX_RECORD_NUMBER:
        raise FinishError(f"{own} has reached the log entry number limit of {MAX_RECORD_NUMBER}")
    entry = (
        f"## {number}. {datetime.now():%Y-%m-%d %H:%M:%S}: {title}\n\n- Reported as: done\n- Model: {model}\n"
        f"- Task: {plan_path}:{task.line}\n- Job: {job}\n- Sequence: {history.next_sequence}\n"
        + "".join(f"- Result: {quoted(name)} (sha256 {value})\n" for name, value in digests)
        + (f"- Also new or changed: {_names(other)}\n" if other else "")
        + f"- What was done: {text}\n"
    )
    newline = "\r\n" if "\r\n" in log else "\n"
    start = (old or heading.encode()).rstrip(b"\r\n")
    folder.mkdir(parents=True, exist_ok=True)
    replace_file(path, old, start + ("\n\n" + entry).replace("\n", newline).encode())
    shown = [_shown(root, name) for name in list(results)[:_SHOWN_FILES]]
    if len(results) > _SHOWN_FILES:
        shown.append(f"{len(results) - _SHOWN_FILES} more files are saved.")
    passed = f"All {len(checks)} checks passed. " if len(checks) > 1 else "The check passed. " if checks else ""
    return "\n".join([*shown, f"{passed}The task is reported as done. {COMPLETE}"])


def status_facts(snapshot: Snapshot) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The open tasks of local models that are reported as done, and those given out without any result."""
    from sk8r.plan import parse_plan

    config, root = snapshot.config, snapshot.root
    if not any(mate.local for mate in config.teammates.values()):
        return {}, []
    plan = parse_plan(snapshot.plan_text, config)
    records = Records.read(root, config)
    done, given, waiting, warnings = [], [], [], []
    current = set()
    duplicates = {warning.line for warning in plan.warnings if warning.code == "title-twice"}
    for task in plan.tasks:
        if task.completed or not uses_checks(config, task.assignee) or task.line in duplicates:
            continue
        code, model = job_code(task), str(task.assignee)
        current.add((code, model))
        if records.problems:
            for kind, message in records.problems:
                warnings.append(
                    {"code": kind, "line": task.line, "message": f"{message}; sk8r cannot tell the state of this job"}
                )
            continue
        try:
            history = records.history(code, model)
        except JobError as exc:
            warnings.append({"code": "job-sequence-tie", "line": task.line, "message": str(exc)})
            continue
        latest = history.latest
        title = task_title(task)
        if (item := history.waiting) is not None:
            waiting.append(
                {
                    "number": item.number,
                    "question": item.question,
                    "task": title,
                    "line": task.line,
                    "plan": item.plan,
                    "asked_by": item.model,
                    "asked_on": item.asked,
                }
            )
        elif isinstance(latest, dict):
            given.append({"line": task.line, "task": title, "model": model, "given_out": latest["time"]})
        elif isinstance(latest, Report):
            _, checks, _ = split_notes(task.notes)
            read = reader(root)
            for check in checks:
                if check.source is not None and (problem := run_check(read, check)):
                    warnings.append(
                        {
                            "code": "comparison-failed",
                            "line": task.line,
                            "message": (
                                f"{check.path} no longer passes its comparison with {check.source} ({problem})"
                            ),
                        }
                    )
            done.append(
                {
                    "line": task.line,
                    "task": title,
                    "model": model,
                    "time": latest.time,
                    "log": latest.log,
                    "results": [name for name, _ in latest.results],
                    "changed_since": [name for name, value in latest.results if digest(root / name)[:12] != value],
                    "same_as_before": any(
                        r.sequence < latest.sequence and dict(r.results) == dict(latest.results)
                        for r in history.reports
                    ),
                    "other_files": latest.other,
                    "summary": latest.text,
                }
            )
    for item in records.questions.open:
        if item.job and (item.job, item.model) not in current:
            warnings.append(
                {
                    "code": "question-lost",
                    "line": None,
                    "message": f"question {item.number} has no matching open job for {item.title!r}",
                }
            )
    if not current:
        warnings.extend(
            {"code": kind, "line": None, "message": message}
            for kind, message in records.problems
            if kind == "notes-unread"
        )
    facts: dict[str, Any] = {}
    if records.questions.items:
        facts["questions"] = {
            "open": sorted(waiting, key=lambda q: q["number"]),
            "answered": sum(q.answer is not None for q in records.questions.items),
        }
    if done:
        facts["reported_done"] = done
    if given:
        facts["no_result"] = given
    return facts, warnings


def status_lines(data: Any) -> list[str]:
    """Both lists as `sk8r status` prints them."""
    lines = ["Reported done, waiting for the lead:"] if data.get("reported_done") else []
    for item in data.get("reported_done", ()):
        lines += [
            f"  L{item['line']}: {item['task']} | {item['model']} | {item['time']}",
            f"    {_names(item['results'])}: {item['summary']}",
        ]
        if item["changed_since"]:
            lines.append(f"    changed since then: {_names(item['changed_since'])}")
        if item["same_as_before"]:
            lines.append("    the same result as in an earlier report")
        if item["other_files"]:
            lines.append(f"    also new or changed: {item['other_files']}")
    if data.get("no_result"):
        lines.append("Given out, no result yet (still working, or ended without one):")
    lines += [f"  L{i['line']}: {i['task']} | {i['model']} | {i['given_out']}" for i in data.get("no_result", ())]
    return lines


def command(args: argparse.Namespace) -> int:
    """``sk8r finish``: exit 0 only when the task is reported as done."""
    from sk8r.brief import BriefError, find_task
    from sk8r.config import ConfigError
    from sk8r.plan import parse_plan
    from sk8r.status import gather_snapshot

    try:
        snapshot = gather_snapshot(args.project or Path.cwd(), committed_only=True)
        plan_path = snapshot.data["source"]["plan"]
        plan = parse_plan(snapshot.plan_text, snapshot.config)
        task = find_task(plan, plan_path, args.task)
        print(finish(snapshot.root, snapshot.config, plan, plan_path, task, " ".join(args.text)))
    except (BriefError, FinishError, JobError, QuestionError) as exc:
        print(f"Not finished: {exc}", file=sys.stderr)
        return 1
    except (GitError, ConfigError, PathError, SafeWriteError, OSError, ValueError) as exc:
        print(f"Not finished, because sk8r could not check it: {exc}", file=sys.stderr)
        return 1
    return 0
