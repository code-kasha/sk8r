"""Pure, deliberately limited Markdown plan dialect; no filesystem or Git access.

All checklist bullets are supported. Only column-zero tasks count; indented
checklists attach to the nearest less-indented task in the same section.
Trailer fields require single backticks and a colon; surrounding whitespace is
trimmed. Unknown fields survive, duplicate values retain their first occurrence.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, replace

from sk8r.config import Config, PackSettings
from sk8r.patterns import PatternError, validate_pattern
from sk8r.taskcheck import split_notes
from sk8r.tomlwriter import toml_string

_TASK = re.compile(r"^([ \t]*)[-*+] \[([ xX])\] (.*)$")
_FIELD = re.compile(r"`([^`:\s]+)\s*:\s*([^`]*)`")
MISPLACED_CLAIM = "claim-on-continuation"


@dataclass(frozen=True)
class PlanWarning:
    """A problem found in the plan, with its code (see DESIGN, "Plan dialect") and line."""

    code: str
    line: int
    message: str


@dataclass(frozen=True)
class Task:
    """One checklist item: its text without trailer fields, its fields and where it sits.

    ``top_level`` tasks start in column zero and count for progress within a phase;
    ``phase_line`` is ``None`` outside the counted phases.
    """

    text: str
    completed: bool
    line: int
    fields: tuple[tuple[str, str], ...]
    parent_line: int | None
    phase_line: int | None
    top_level: bool
    notes: tuple[str, ...] = ()  # indented plain lines right after the task, stripped (Step 4.4)
    misplaced_claims: tuple[tuple[int, str, str], ...] = ()

    def field(self, key: str) -> str | None:
        """Return the first value of trailer field ``key``, or ``None`` when the task has none."""
        return next((value for name, value in self.fields if name == key), None)

    @property
    def display_title(self) -> str:
        """Show the title without trailer remnants, bold markers or inline code fences."""
        title = self.text.partition(" · ")[0] if self.fields else self.text
        title = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"\1", title)
        return re.sub(r"(?<!`)(`+)(?!`)(.+?)\1(?!`)", r"\2", title).strip() or "(no title)"

    @property
    def assignee(self) -> str | None:
        """The ``assigned_to`` field, or ``None`` for an unassigned task."""
        return self.field("assigned_to")

    @property
    def may_create(self) -> tuple[str, ...]:
        """The task's own ``may_create`` patterns (comma-separated); invalid ones are left out."""
        return task_patterns(self.field("may_create") or "")[0]

    def claim_warnings(self) -> tuple[PlanWarning, ...]:
        """Point from ignored claim fields to the task's first line."""
        return tuple(
            PlanWarning(MISPLACED_CLAIM, line, f"Keep one `{key}` on the first line (L{self.line}) after ` · `.")
            for line, key, _ in self.misplaced_claims
        )


def task_patterns(value: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Split a ``may_create`` field into its valid patterns and the problems of the invalid ones."""
    valid, problems = [], []
    for item in (part.strip() for part in value.split(",")):
        if not item:
            continue
        try:
            valid.append(validate_pattern(item))
        except PatternError as exc:
            problems.append(f"{item!r} {exc}")
    return tuple(valid), tuple(problems)


@dataclass(frozen=True)
class Phase:
    """A counted ``##`` section and every task under it, nested ones included."""

    title: str
    line: int
    tasks: tuple[Task, ...]

    @property
    def progress(self) -> tuple[int, int]:
        """Completed and total top-level tasks of this phase."""
        tasks = tuple(task for task in self.tasks if task.top_level)
        return sum(task.completed for task in tasks), len(tasks)


@dataclass(frozen=True)
class Plan:
    """A parsed plan: counted phases, every task in source order, and warnings by line."""

    phases: tuple[Phase, ...]
    tasks: tuple[Task, ...]
    warnings: tuple[PlanWarning, ...]

    def claim_warnings(self, branch: str) -> tuple[PlanWarning, ...]:
        """Return continuation warnings for tasks that name this branch on either line."""
        return tuple(
            warning
            for task in self.tasks
            if task.field("branch") == branch or any(k == "branch" and v == branch for _, k, v in task.misplaced_claims)
            for warning in task.claim_warnings()
        )

    @property
    def progress(self) -> tuple[int, int]:
        """Completed and total top-level tasks across all phases."""
        counts = [phase.progress for phase in self.phases]
        return sum(done for done, _ in counts), sum(total for _, total in counts)

    @property
    def current_phase(self) -> Phase | None:
        """The first phase with unfinished tasks, or ``None`` when everything is done."""
        return next((phase for phase in self.phases if phase.progress[0] < phase.progress[1]), None)


def parse_plan(text: str, settings: Config) -> Plan:
    r"""Parse plan text in the dialect described in the module docstring.

    Args:
        text: The plan's Markdown; lines split on ``\n`` only, so line numbers match editors and Git.
        settings: Supplies the counted phase prefixes and the known teammates.

    Returns:
        The plan with its warnings sorted by line. Parsing never fails: lines
        outside the dialect are skipped.
    """
    tasks, warnings, headings, stack = [], [], [], []
    notes: dict[int, list[str]] = {}
    misplaced: dict[int, list[tuple[int, str, str]]] = {}
    open_notes: int | None = None  # the task whose note lines are being collected
    phase_line = None
    heading: tuple[int, str] | None = None
    first_omitted: tuple[int, str] | None = None
    fence = None
    known = {mate.identifier(key) for key, mate in settings.teammates.items()}
    inactive = {mate.identifier(key) for key, mate in settings.teammates.items() if not mate.active}

    def warn(code, line, message):
        warnings.append(PlanWarning(code, line, message))

    for line, raw in enumerate(text.split("\n"), 1):
        raw = raw.removesuffix("\r")
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", raw)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= fence[1] and not marker[2].strip():
                fence = None
            continue
        # Fences use line-relative indentation, including within lists.
        if marker and (marker[1][0] != "`" or "`" not in marker[2]):
            fence = (marker[1][0], len(marker[1]))
            continue
        # A task's notes: indented plain lines right after it; a blank or unindented line ends them.
        if open_notes is not None and raw[:1] in (" ", "\t") and raw.strip() and not _TASK.match(raw):
            notes.setdefault(open_notes, []).append(raw.strip())
            for field in _FIELD.finditer(raw):
                if field[1] in ("assigned_to", "branch"):
                    misplaced.setdefault(open_notes, []).append((line, field[1], field[2].strip()))
            continue
        open_notes = None
        if raw.startswith("## "):
            title = raw[3:].strip()
            heading = (line, title)
            phase_line = line if title.startswith(settings.pack.phase_prefixes) else None
            if phase_line:
                headings.append((title, line))
            stack.clear()
            continue
        match = _TASK.match(raw)
        if not match:
            continue
        indent = len(match[1].expandtabs(4))
        if indent == 0 and phase_line is None and first_omitted is None:
            first_omitted = heading if heading is not None else (line, "")
        while stack and stack[-1][0] >= indent:
            stack.pop()
        body = match[3]
        fields = []
        if " · " in body:
            title, trailer = body.split(" · ", 1)
            seen = set()
            for field in _FIELD.finditer(trailer):
                key, value = field[1], field[2].strip()
                if key in seen:
                    warn("duplicate-field", line, f"duplicate field {key!r}; first value retained")
                seen.add(key)
                fields.append((key, value))
            if fields:
                remainder = _FIELD.sub("", trailer).strip(" ·")
                body = title + (" · " + remainder if remainder else "")
        task = Task(
            body, match[2] != " ", line, tuple(fields), stack[-1][1] if stack else None, phase_line, indent == 0
        )
        tasks.append(task)
        stack.append((indent, line))
        open_notes = line
        assignee, branch = task.field("assigned_to"), task.field("branch")
        if known and assignee and assignee not in known:
            warn("unknown-teammate", line, f"unknown teammate {assignee!r}")
        if branch and not assignee:
            warn("lock-without-assignee", line, f"branch {branch!r} has no assignee")
        if branch and task.completed:
            warn("completed-lock", line, f"completed task retains branch {branch!r}")
        if assignee in inactive and not task.completed:
            warn("assignee-inactive", line, f"open task assigned to inactive teammate {assignee!r}")
        for problem in task_patterns(task.field("may_create") or "")[1]:
            warn("may-create-invalid", line, f"may_create pattern {problem}")
    tasks = [
        replace(task, notes=tuple(notes[task.line]), misplaced_claims=tuple(misplaced.get(task.line, ())))
        if task.line in notes
        else task
        for task in tasks
    ]
    warnings.extend(warning for task in tasks for warning in task.claim_warnings())
    local = {mate.identifier(key) for key, mate in settings.teammates.items() if mate.local}
    for task in tasks:
        if task.completed or not task.assignee:
            continue
        _, checks, problems = split_notes(task.notes)
        if task.assignee in local:
            for problem in problems:
                warn("check-invalid", task.line, f"check {problem}")
        elif checks:
            warn("check-ignored", task.line, f"checks are for local models; {task.assignee!r} is not marked local")
    titles = Counter(task_title(task) for task in tasks)
    for task in tasks:
        if task.assignee in local and not task.completed and titles[task_title(task)] > 1:
            message = "another task has the same title, so questions and results cannot be matched; rename one of them"
            warn("title-twice", task.line, message)
    branches = {}
    for task in tasks:
        branch = task.field("branch")
        if branch and not task.completed:
            branches.setdefault(branch, []).append(task)
    for branch, claims in branches.items():
        if len(claims) > 1:
            for task in claims:
                warn("duplicate-branch", task.line, f"multiple open tasks claim branch {branch!r}")
    phases = tuple(
        Phase(title, line, tuple(task for task in tasks if task.phase_line == line)) for title, line in headings
    )
    if first_omitted is not None:
        line, title = first_omitted
        counted = any(task.top_level and task.phase_line is not None for task in tasks)
        code = "uncounted-tasks" if counted else "no-counted-tasks"
        summary = "some checklist tasks are missing from progress" if counted else "no checklist tasks are counted"
        prefixes = " or ".join(repr(prefix) for prefix in settings.pack.phase_prefixes)
        advice = f"Put tasks below a ## heading that starts with {prefixes}"
        if title:
            warn(
                code,
                line,
                f"{summary}. First omitted heading: ## {title}. "
                f"{advice}, or add {toml_string(title)} to pack.phase_prefixes.",
            )
        else:
            warn(code, line, f"{summary}. {advice}, or add a heading and include it in pack.phase_prefixes.")
    return Plan(phases, tuple(tasks), tuple(sorted(warnings, key=lambda item: item.line)))


def task_title(task: Task) -> str:
    """The task's name as a local model's questions and reports record it: its text without bold signs."""
    return " ".join(task.text.replace("**", "").split()) or "(no title)"


def job_code(task: Task) -> str:
    """Hash the committed assignment, including the set of task-specific file permissions."""
    fields = (task_title(task), task.assignee or "", task.notes, sorted(set(task.may_create)))
    encoded = json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:12]


def next_tasks(plan: Plan, settings: PackSettings) -> tuple[Task, ...]:
    """Select unfinished counted tasks in source order, across all phases."""
    result, counts = [], {}
    for task in plan.tasks:
        if len(result) >= settings.next_tasks:
            break
        if task.phase_line is None or not task.top_level or task.completed:
            continue
        if counts.get(task.assignee, 0) >= settings.next_tasks_each:
            continue
        result.append(task)
        counts[task.assignee] = counts.get(task.assignee, 0) + 1
    return tuple(result)
