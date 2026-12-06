"""`sk8r check <task>`: test a local model's result against the checks in its task (Step 11.4, D56).

A check is an indented note line of a task, ``check: <path> <kind> [value]``. The lines come from
the records branch's committed plan, so a builder cannot pass by weakening its own task; the files
come from the working folder. Files are only read, and nothing is ever run. A check finds a missing
or misshapen result; it cannot tell whether a number in a right-looking table is right.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import io
import json
import re
import sys
import tomllib
import unicodedata
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from functools import cache, partial
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from sk8r.paths import PathError, resolve_inside, validate_relative

if TYPE_CHECKING:
    from sk8r.config import Config
    from sk8r.plan import Task

CHECK_VERSION = 1
KINDS = (
    "exists",
    "header",
    "rows",
    "filled",
    "decimals",
    "dates",
    "one-of",
    "sorted",
    "unique",
    "same-as",
    "mentions",
    "without",
    "max-words",
    "valid",
)
VALID_SUFFIXES = (".json", ".toml", ".py")
MAX_BYTES = 20_000_000
_PREFIX = re.compile(r"^check\s*:\s*(.*)$", re.IGNORECASE)
_LINE = re.compile(r'^(?:"([^"]+)"|(\S+))\s+(\S+)(?:\s+(.*))?$')
_FIRST = re.compile(r'^(?:"([^"]+)"|([^\s"]\S*))(?:\s+(.*))?$')
_NUMBER = re.compile(r"[+-]?[0-9]+(?:\.[0-9]+)?")


def _quoted(word: str) -> str:
    return " or ".join(f'"{option.strip()}"' for option in word.split("|"))


class CheckError(ValueError):
    """A check line does not follow the format, or a task's checks cannot be used."""


@dataclass(frozen=True)
class Check:
    """One check: the file it looks at, its kind and what the file must have."""

    path: PurePosixPath
    kind: str
    header: str = ""
    number: int = 0
    words: tuple[str, ...] = ()
    columns: tuple[str, ...] = ()
    source: PurePosixPath | None = None

    @property
    def wanted(self) -> str:
        """What the check asks for, in plain words, as briefs and results show it."""
        return f"{self.path}: {self._wanted()}"

    def _wanted(self) -> str:
        columns = ", ".join(self.columns)
        match self.kind:
            case "exists":
                return "exists and is not empty"
            case "header":
                table = ", and every row has as many columns" if _is_table(self.path) else ""
                return f"the first line is exactly {self.header}{table}"
            case "rows":
                return f"has {self.number} row{'' if self.number == 1 else 's'} below the first line"
            case "filled":
                return f"no empty cells in {columns}" if columns else "no empty cells"
            case "decimals" if self.number == 0:
                return f"whole numbers in {columns}"
            case "decimals":
                example = "0." + "0" * self.number
                return f"numbers with exactly {self.number} decimals in {columns}, such as {example}"
            case "dates":
                return f"dates written as YYYY-MM-DD in {columns}"
            case "one-of":
                return f"only {' or '.join(self.words)} in {columns}"
            case "sorted":
                order = [f"{c[1:]} (highest or last first)" if c.startswith("-") else c for c in self.columns]
                return "rows sorted by " + ", then by ".join(order)
            case "unique":
                return f"no two rows with the same {' and '.join(self.columns)}"
            case "same-as":
                return f"{self.columns[0]} has the same entries in the same order as {self.columns[1]} in {self.source}"
            case "without":
                return "does not mention " + ", ".join(_quoted(word) for word in self.words)
            case "max-words":
                return f"has at most {self.number} words"
            case "valid":
                return f"can be read as {self.path.suffix.lower()[1:]}, without mistakes in its form"
            case _:
                return "mentions " + ", ".join(_quoted(word) for word in self.words)


def _is_table(path: PurePosixPath) -> bool:
    return path.suffix.lower() == ".csv"


def check_text(note: str) -> str | None:
    """Return what follows ``check:`` in a task's note line, or ``None`` for an ordinary note."""
    match = _PREFIX.match(note)
    return match[1].strip() if match else None


def parse_check(text: str) -> Check:
    """Read ``<path> <kind> [value]``; a path with spaces goes in double quotes.

    Raises:
        CheckError: with what is wrong, for the lead who wrote the line.
    """
    match = _LINE.match(text.strip())
    if not match:
        raise CheckError(f"needs a file and one of {', '.join(KINDS)}")
    kind, value = match[3], (match[4] or "").strip()
    if kind not in KINDS:
        raise CheckError(f"unknown kind {kind!r}; use {', '.join(KINDS)} (a path with spaces needs double quotes)")
    try:
        path = validate_relative(match[1] or match[2])
    except PathError as exc:
        raise CheckError(f"the file {exc}") from exc
    if path == PurePosixPath("."):
        raise CheckError("needs a file, not the project folder")
    if kind in {"exists", "valid"}:
        if value:
            raise CheckError(f"{kind} takes nothing after it")
        if kind == "valid" and path.suffix.lower() not in VALID_SUFFIXES:
            raise CheckError(f"valid works for {', '.join(VALID_SUFFIXES)} files")
        return Check(path, kind)
    if kind == "filled" and not value:
        return Check(path, kind)
    if not value:
        raise CheckError(f"{kind} needs a value after it")
    return _parse_value(path, kind, value)


def _parse_value(path: PurePosixPath, kind: str, value: str) -> Check:
    match kind:
        case "header":
            return Check(path, kind, header=value)
        case "rows" | "max-words":
            return Check(path, kind, number=_whole(kind, value))
        case "mentions" | "without":
            words = _items(kind, value, "word")
            if any(not option.strip() for word in words for option in word.split("|")):
                raise CheckError(f"{kind} has a | without a word on both sides")
            return Check(path, kind, words=words)
        case "decimals":
            number, rest = _first(kind, value, "a number of decimals and then the columns, such as decimals 2 price")
            decimals = _whole(kind, number)
            if decimals > 9:
                raise CheckError("decimals can be at most 9")
            return Check(path, kind, number=decimals, columns=_items(kind, rest, "column"))
        case "one-of":
            column, rest = _first(kind, value, "a column and then the allowed entries, such as one-of status open,done")
            return Check(path, kind, columns=(column,), words=_items(kind, rest, "entry"))
        case "same-as":
            name, rest = _first(kind, value, "a file and then a column, such as same-as data/guests.csv name")
            column, other = _first(kind, rest, "")
            other, more = _first(kind, other, "") if other else (column, "")
            if more:
                raise CheckError("same-as takes a file, a column and at most one more column")
            try:
                source = validate_relative(name)
            except PathError as exc:
                raise CheckError(f"the file {exc}") from exc
            return Check(path, kind, columns=(column, other), source=source)
        case _:  # filled, dates, sorted, unique
            columns = _items(kind, value, "column")
            if kind == "sorted" and "-" in columns:
                raise CheckError("sorted has a - without a column")
            return Check(path, kind, columns=columns)


def _whole(kind: str, value: str) -> int:
    if not re.fullmatch(r"[0-9]{1,9}", value):
        raise CheckError(f"{kind} needs a whole number, not {value!r}")
    return int(value)


def _first(kind: str, value: str, needs: str) -> tuple[str, str]:
    """Split off the first word, or the first part in double quotes."""
    match = _FIRST.match(value)
    if not match or (needs and not match[3]):
        raise CheckError(f"{kind} needs {needs}" if needs else f"{kind} has a double quote without its partner")
    return match[1] or match[2], (match[3] or "").strip()


def _items(kind: str, value: str, what: str) -> tuple[str, ...]:
    """Read a list with commas; an item that contains a comma goes in double quotes."""
    if value.count('"') % 2:
        raise CheckError(f"{kind} has a double quote without its partner")
    items = tuple(word for item in next(csv.reader([value], skipinitialspace=True)) if (word := item.strip()))
    if not items:
        raise CheckError(f"{kind} needs at least one {what}")
    return items


def split_notes(notes: tuple[str, ...]) -> tuple[tuple[str, ...], tuple[Check, ...], tuple[str, ...]]:
    """Split a task's notes into ordinary notes, its valid checks and the problems of the invalid ones."""
    plain, checks, problems = [], [], []
    for note in notes:
        text = check_text(note)
        if text is None:
            plain.append(note)
            continue
        try:
            checks.append(parse_check(text))
        except CheckError as exc:
            problems.append(f"{note!r}: {exc}")
    return tuple(plain), tuple(checks), tuple(problems)


def uses_checks(config: Config, assignee: str | None) -> bool:
    """Whether the task's builder is a local model; only their tasks have checks (D56)."""
    found = config.teammate(assignee) if assignee else None
    return bool(found and found[1].local)


def _plain(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def mentions(text: str, word: str) -> bool:
    """Whether ``text`` has ``word`` as a whole, ignoring letter case and line breaks.

    ``9|nine`` is found when either is there.

    284 is not found in 1284, 1,284 or 284.5, and "week" is not found in "weeks". Scripts written
    without spaces between words are searched without looking at the neighbouring characters.
    """
    if "|" in word:
        return any(mentions(text, option) for option in word.split("|"))
    word = _plain(word)
    before = after = ""
    if word[0].isalnum() and unicodedata.category(word[0]) != "Lo":
        before = r"(?<!\w)" + (r"(?<!\d[.,])" if word[0].isdigit() else "")
    if word[-1].isalnum() and unicodedata.category(word[-1]) != "Lo":
        after = r"(?!\w)" + (r"(?![.,]\d)" if word[-1].isdigit() else "")
    return re.search(before + re.escape(word) + after, _plain(text)) is not None


Reader = Callable[[PurePosixPath], tuple[bytes, str]]


def reader(root: Path) -> Reader:
    """Read each file once, so that all checks of one run, and whoever asks afterwards, see the same bytes."""
    return cache(partial(_read, root))


def _read(root: Path, path: PurePosixPath) -> tuple[bytes, str]:
    """The file's bytes, or why it cannot be checked."""
    try:
        target = resolve_inside(root, path)
        if not target.exists():
            return b"", "the file does not exist"
        if not target.is_file():
            return b"", "it is not a file"
        if target.stat().st_size > MAX_BYTES:
            return b"", f"it is larger than {MAX_BYTES // 1_000_000} MB"
        data = target.read_bytes()
    except (PathError, OSError) as exc:
        return b"", f"it cannot be read: {exc}"
    return data, "" if data.removeprefix(b"\xef\xbb\xbf").strip() else "the file is empty"


class _Problem(Exception):
    """What is wrong with the file, in words for the model that has to fix it."""


def _text(read: Reader, path: PurePosixPath) -> str:
    data, problem = read(path)
    if problem:
        raise _Problem(problem)
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _Problem("it is not UTF-8 text; save it as UTF-8") from None


def _rows(text: str) -> list[list[str]]:
    """The table's rows with the heading first. Blank lines are left out; a line of commas is a row of empty cells."""
    csv.field_size_limit(MAX_BYTES)  # Python's own limit for one cell is far below that of the file
    try:
        table = csv.reader(io.StringIO(text, newline=""), strict=True)
        rows = [row for row in table if row]
    except csv.Error as exc:
        if "unexpected end" in str(exc):
            raise _Problem("it cannot be read as a table: a double quote is opened and never closed") from exc
        if "expected after" in str(exc):
            raise _Problem(
                f"it cannot be read as a table: near line {table.line_num}, there is text after a closing double quote; "
                "put the whole cell in quotes, and write a quote inside it twice"
            ) from exc
        raise _Problem(f"it cannot be read as a table: {exc}") from exc
    return [[cell.strip() for cell in row] for row in rows]


def _where(number: int, row: list[str]) -> str:
    """Name a row for a person or a model: its number below the heading and its first entry."""
    return f"row {number} ({row[0][:40]})" if row[0] else f"row {number}"


def _some(problems: list[str]) -> str:
    more = f"; and {len(problems) - 3} more" if len(problems) > 3 else ""
    return "; ".join(problems[:3]) + more


def _table(text: str) -> tuple[list[str], list[list[str]]]:
    """The heading and the rows below it, all with the same number of columns."""
    heading, *rows = _rows(text) or [[]]
    uneven = [
        f"{_where(number, row)} has {len(row)} column{'' if len(row) == 1 else 's'}"
        for number, row in enumerate(rows, 1)
        if len(row) != len(heading)
    ]
    if uneven:
        raise _Problem(f"the first line has {len(heading)}, but {_some(uneven)}; an empty cell still needs its comma")
    return heading, rows


def _column(heading: list[str], name: str) -> int:
    if heading.count(name) == 1:
        return heading.index(name)
    if name in heading:
        raise _Problem(f"the first line has the column {name} more than once")
    raise _Problem(f"the first line has no column {name}; it has {', '.join(heading)[:200]}")


def _letters(text: str) -> str:
    """Text as a person sorts it: without letter case or accents."""
    return "".join(c for c in unicodedata.normalize("NFKD", _plain(text)) if not unicodedata.combining(c))


def _is_date(cell: str) -> bool:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", cell):
        return False
    try:
        datetime.date.fromisoformat(cell)
    except ValueError:
        return False
    return True


def _check_cells(check: Check, heading: list[str], rows: list[list[str]]) -> None:
    """The kinds that look at each cell by itself. Only ``filled`` minds an empty one."""
    number_form = re.compile(r"[+-]?[0-9]+" + (rf"\.[0-9]{{{check.number}}}" if check.number else ""))
    bad = []
    for name in check.columns or heading:
        index = _column(heading, name)
        for number, row in enumerate(rows, 1):
            cell = row[index]
            if check.kind == "filled":
                wrong = not cell
            elif check.kind == "decimals":
                wrong = bool(cell) and not number_form.fullmatch(cell)
            elif check.kind == "dates":
                wrong = bool(cell) and not _is_date(cell)
            else:
                wrong = bool(cell) and cell not in check.words
            if wrong:
                bad.append(f"{_where(number, row)} has {repr(cell[:60]) if cell else 'nothing'} in {name}")
    if bad:
        hint = "; if a value is not known, ask for it and do not make it up" if check.kind == "filled" else ""
        raise _Problem(_some(bad) + hint)


def _check_sorted(check: Check, heading: list[str], rows: list[list[str]]) -> None:
    """Numbers sort by value when the whole column has them, everything else as text."""
    keys: list[tuple[list[Any], bool]] = []
    for name in check.columns:
        down = name.startswith("-")
        name = name[1:] if down else name
        index = _column(heading, name)
        cells = [row[index] for row in rows]
        if "" in cells:
            number = cells.index("") + 1
            raise _Problem(f"{_where(number, rows[number - 1])} has nothing in {name} to sort by")
        numeric = all(_NUMBER.fullmatch(cell) for cell in cells)
        keys.append(([Decimal(cell) if numeric else _letters(cell) for cell in cells], down))
    for number in range(1, len(rows)):
        for values, down in keys:
            before, after = values[number - 1], values[number]
            if before == after:
                continue
            if (before < after) == down:
                above, row = _where(number, rows[number - 1]), _where(number + 1, rows[number])
                raise _Problem(f"{row} must come before {above}")
            break


def _check_unique(check: Check, heading: list[str], rows: list[list[str]]) -> None:
    indexes = [_column(heading, name) for name in check.columns]
    seen: dict[tuple[str, ...], int] = {}
    for number, row in enumerate(rows, 1):
        first = seen.setdefault(tuple(_plain(row[index]) for index in indexes), number)
        if first != number:
            raise _Problem(f"rows {first} and {number} both have {', '.join(row[index] for index in indexes)[:200]}")


def _check_same(check: Check, read: Reader, heading: list[str], rows: list[list[str]]) -> None:
    assert check.source is not None
    own, other = check.columns
    found = [row[_column(heading, own)] for row in rows]
    try:
        source_heading, source_rows = _table(_text(read, check.source))
        # A spreadsheet often saves empty rows at the end of the owner's table; they are no entries.
        wanted = [row[_column(source_heading, other)] for row in source_rows if any(row)]
    except _Problem as exc:
        raise _Problem(f"it cannot be compared with {check.source}: {exc}") from exc
    if found == wanted:
        return
    missing = [repr(cell[:60]) for cell in wanted if cell not in found]
    extra = [repr(cell[:60]) for cell in found if cell not in wanted]
    if missing or extra:
        parts = [f"missing {_some(missing)}"] if missing else []
        raise _Problem("; ".join([*parts, f"not in {check.source}: {_some(extra)}"] if extra else parts))
    if len(found) != len(wanted):
        raise _Problem(f"it has {len(found)} rows and {check.source} has {len(wanted)}")
    number = next(n for n, (a, b) in enumerate(zip(found, wanted, strict=True), 1) if a != b)
    raise _Problem(
        f"the order is different: row {number} has {found[number - 1]!r} and should have {wanted[number - 1]!r}"
    )


def _no_constant(name: str) -> None:
    """Python reads and writes ``NaN`` and ``Infinity``; JSON has neither, and other programs refuse the file."""
    raise ValueError(f"{name} is not allowed in JSON; use null or a text")


def _check_valid(path: PurePosixPath, text: str) -> None:
    """Parse the file; a program is only read, never run."""
    try:
        match path.suffix.lower():
            case ".json":
                json.loads(text, parse_constant=_no_constant)
            case ".toml":
                tomllib.loads(text)
            case _:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    compile(text, path.name, "exec", dont_inherit=True)  # finds more than ast.parse, and runs nothing
    except SyntaxError as exc:
        raise _Problem(f"line {exc.lineno}: {exc.msg}") from exc
    except ValueError as exc:
        raise _Problem(str(exc)) from exc
    except (RecursionError, MemoryError) as exc:
        raise _Problem("it is nested too deeply to read") from exc


def _test(read: Reader, check: Check) -> None:
    if check.kind == "exists":
        _, problem = read(check.path)
        if problem:
            raise _Problem(problem)
        return
    text = _text(read, check.path)
    match check.kind:
        case "header":
            first = text.split("\n", 1)[0].rstrip()
            if first != check.header:
                raise _Problem(f"the first line is {first[:200]!r}")
            if _is_table(check.path):
                _table(text)
        case "rows":
            found = max(len(_rows(text)) - 1, 0)
            if found != check.number:
                raise _Problem(f"found {found}")
        case "mentions":
            if missing := [word for word in check.words if not mentions(text, word)]:
                raise _Problem("missing " + ", ".join(_quoted(word) for word in missing))
        case "without":
            if present := [word for word in check.words if mentions(text, word)]:
                raise _Problem("it mentions " + ", ".join(_quoted(word) for word in present))
        case "max-words":
            found = sum(any(c.isalnum() for c in word) for word in text.split())
            if found > check.number:
                raise _Problem(f"it has {found}")
        case "valid":
            _check_valid(check.path, text)
        case "sorted":
            _check_sorted(check, *_table(text))
        case "unique":
            _check_unique(check, *_table(text))
        case "same-as":
            _check_same(check, read, *_table(text))
        case _:
            _check_cells(check, *_table(text))


def run_check(read: Reader, check: Check) -> str:
    """Test one check; return what is wrong, or an empty string when it passes."""
    try:
        _test(read, check)
    except _Problem as exc:
        return str(exc)
    return ""


def check_task(config: Config, task: Task, read: Reader) -> list[dict[str, Any]]:
    """Run every check of ``task``.

    Raises:
        CheckError: the task has no checks to rely on. That is never reported as a pass.
    """
    if not uses_checks(config, task.assignee):
        raise CheckError(
            f"checks are for local models, and {task.assignee or 'nobody'} is assigned; "
            "a local model has local = true in its [teammates] table"
        )
    _, checks, problems = split_notes(task.notes)
    if problems:
        raise CheckError("the plan has a check that cannot be used: " + "; ".join(problems))
    if not checks:
        raise CheckError("the task has no checks; the lead adds them under it as lines starting with check:")
    results = []
    for check in checks:
        problem = run_check(read, check)
        results.append(
            {
                "path": str(check.path),
                "kind": check.kind,
                "wanted": check.wanted,
                "passed": not problem,
                "problem": problem,
            }
        )
    return results


def command(args: argparse.Namespace) -> int:
    """``sk8r check``: print each check with its result; exit 0 only when every one passed."""
    from sk8r.brief import BriefError, find_task
    from sk8r.config import ConfigError
    from sk8r.git import GitError, find_root
    from sk8r.plan import parse_plan
    from sk8r.status import gather_snapshot

    try:
        project = args.project or Path.cwd()
        snapshot = gather_snapshot(project, committed_only=True)
        source = snapshot.data["source"]
        task = find_task(parse_plan(snapshot.plan_text, snapshot.config), source["plan"], args.task)
        results = check_task(snapshot.config, task, reader(find_root(project)))
    except (BriefError, CheckError) as exc:
        print(f"sk8r: {exc}. Checks are read from the committed plan.", file=sys.stderr)
        return 1
    except (GitError, ConfigError, PathError, OSError, ValueError) as exc:
        print(f"sk8r: cannot read the recorded plan: {exc}", file=sys.stderr)
        return 1
    failed = sum(not result["passed"] for result in results)
    title = task.text.replace("**", "").strip()
    if args.json:
        data = {
            "check_version": CHECK_VERSION,
            "source": source["label"],
            "task": {"line": task.line, "title": task.text},
            "passed": not failed,
            "results": results,
        }
        print(json.dumps(data, ensure_ascii=False))
        return 1 if failed else 0
    print(f"{source['plan']}:{task.line} {title}")
    for result in results:
        print(f"  {'pass' if result['passed'] else 'FAIL'}  {result['wanted']}")
        if not result["passed"]:
            print(f"        {result['problem']}")
    if failed:
        print(f"{failed} of {len(results)} checks failed. Fix the result and run this again.")
    else:
        print(f"All {len(results)} checks passed. They test the form of the result, not whether its facts are right.")
    return 1 if failed else 0
