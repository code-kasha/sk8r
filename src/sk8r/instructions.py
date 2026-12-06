"""Reading instruction files as their readers do, and what must hold before one is edited (Step 8.9)."""

from __future__ import annotations

import os
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

ENTRY_START = b"<!-- sk8r:entry -->"
ENTRY_END = b"<!-- /sk8r:entry -->"
_PREFIX = re.compile(rb"(?:[ \t>]|[-*+][ \t]|\d{1,9}[.)][ \t])*")  # quotes and list signs before the content
_FAR = re.compile(rb"(?:^|>)(?: {4}| {0,3}\t)|[-*+.)](?: {5}| {0,4}\t)")  # indented text, or a list in a list
_INDENTED = re.compile(rb" {4}| {0,3}\t")
_FENCE = re.compile(rb"(`{3,}|~{3,})(.*)")
_QUOTE = re.compile(rb"[ \t]*> ?")
_COMMENT_END = re.compile(rb"-->")
_RAW = (  # HTML that hides everything up to its own end, also empty lines
    (re.compile(rb"<!--"), _COMMENT_END),
    (
        re.compile(rb"<(?:pre|script|style|textarea)(?:[\s>]|$)", re.IGNORECASE),
        re.compile(rb"</(?:pre|script|style|textarea)>", re.IGNORECASE),
    ),
    (re.compile(rb"<\?"), re.compile(rb"\?>")),
    (re.compile(rb"<!\[CDATA\["), re.compile(rb"\]\]>")),
    (re.compile(rb"<![A-Za-z]"), re.compile(rb">")),
)
_TAG = re.compile(rb"""</?[A-Za-z][A-Za-z0-9-]*(?:[\s/](?:"[^"]*"|'[^']*'|[^<>"'])*)?>[ \t]*""")  # alone on its line
_EMPTY = re.compile(rb"[ \t]*| {0,3}>[ \t>]*")  # also in a quote
# A line that starts with one of these is HTML up to the next empty line, wherever it stands (CommonMark 4.6, kind 6).
_BLOCK = re.compile(
    rb"</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|dialog|dir|div|dl|dt"
    rb"|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|hr|html|iframe|legend|li|link|main|menu"
    rb"|menuitem|nav|noframes|ol|optgroup|option|p|param|search|section|summary|table|tbody|td|tfoot|th|thead|title|tr"
    rb"|track|ul)(?:[ \t]|/?>|$)",
    re.IGNORECASE,
)
_CODE_SPAN = re.compile(rb"(?<!`)(`+)(?!`)((?:(?!\n[ \t]*\n).)+?)(?<!`)\1(?!`)", re.DOTALL)
_OPEN_VALUE = re.compile(rb"""=[ \t\n]*(?:"[^"]*|'[^']*)\Z""")  # a tag's attribute that has not ended
_BOM = b"\xef\xbb\xbf"


@dataclass(frozen=True)
class _Hidden:
    """An open code block, comment or raw HTML element, and the quotes and the list item that it is in."""

    end: re.Pattern[bytes]
    quotes: int = 0
    column: int = 0  # a line that starts further left is outside its list item
    fence: bool = False
    paragraph: bool = False  # an empty line ends it, because it is in an HTML element that ends there


_SURE = 2  # the element stands at the start of its line, so it is in no list item
_State = tuple[_Hidden | None, int]  # what is open, and whether the line before is part of an HTML element (1 or _SURE)


def _indent(line: bytes) -> int:
    expanded = line.expandtabs(4)
    return len(expanded) - len(expanded.lstrip(b" "))


def _inside(line: bytes, quotes: int) -> bytes | None:
    """``line`` without its first ``quotes`` quote signs, or ``None`` when it has fewer."""
    for _ in range(quotes):
        found = _QUOTE.match(line)
        if found is None:
            return None
        line = line[found.end() :]
    return line


def _step(state: _State, line: bytes, *, deep: bool) -> list[tuple[str, _State]]:
    """Every kind that ``line`` may have when ``state`` is true before it, each with what is then true after it.

    ``deep``: far indented signs open a code block, as in a list, and are not indented text themselves.
    """
    hidden, html = state
    if hidden is not None:
        rest = _inside(line, hidden.quotes)
        blank = rest is not None and not rest.strip()
        if rest is not None and not (hidden.paragraph if blank else _indent(rest) < hidden.column):
            ended = hidden.end.search(rest) and not (hidden.fence and _indent(rest) > hidden.column + 3)
            return [("hidden", (None if ended else hidden, html))]
        # Its quote, list item or HTML element is over, and it with them.
    html = html if line.strip() else 0
    if _BLOCK.match(line):
        html = _SURE
    within: list[tuple[str, _State]] = []
    if html or _element(line):
        whole = line.lstrip(b" ").startswith(b"<!--") and line.rstrip().endswith(b"-->")
        open_comment = line.rfind(b"<!--") > line.rfind(b"-->")
        after = _Hidden(_COMMENT_END, paragraph=True) if open_comment else None
        within = [("comment" if whole else "text", (after, html or 1))]
        if html == _SURE or (html and line.startswith(b" ")):  # else a list item may end here, and the element with it
            return within
    return within + _open(line, deep=deep)


def _element(line: bytes) -> bool:
    """Whether an HTML element may start on ``line`` that lasts to the next empty line."""
    content = line.lstrip(b" ")
    if len(line) - len(content) > 3 or any(begin.match(content) for begin, _ in _RAW):
        return False
    return bool(_BLOCK.match(content) or _TAG.fullmatch(content))


def _open(line: bytes, *, deep: bool) -> list[tuple[str, _State]]:
    """:func:`_step` for a line outside every code block, comment and HTML element."""
    plain: _State = (None, 0)
    found = _PREFIX.match(line)
    prefix = found[0] if found else b""
    content = line[len(prefix) :]
    fence = _FENCE.match(content)
    if fence and fence[1][:1] == b"`" and b"`" in fence[2]:
        fence = None  # code within the text
    end = next((end for begin, end in _RAW if begin.match(content)), None)
    if fence is None and end is None:
        return [("hidden" if _INDENTED.match(line) or _FAR.search(prefix) else "text", plain)]
    if _FAR.search(prefix) and not deep:
        return [("hidden", plain)]
    if fence is not None:
        end = re.compile(rb"^[ \t]*" + re.escape(fence[1][:1]) + rb"{%d,}[ \t]*$" % len(fence[1]))
    elif end is not None and end.search(content, 2):  # it ends on the same line
        comment = content.startswith(b"<!--")
        return [("hidden" if not comment else "text" if prefix.strip() else "comment", plain)]
    assert end is not None
    quotes = prefix.count(b">")
    inner = _inside(prefix, quotes) or b""
    column = len(inner.expandtabs(4))
    # Without a list sign on this line, its list item may start up to 3 columns further left, or there is none.
    columns = {column} if inner.strip() else {max(0, column - back) for back in range(4)}
    return [("hidden", (_Hidden(end, quotes, at, fence is not None), 0)) for at in columns]


def _read(lines: list[bytes], *, deep: bool) -> list[set[str]]:
    """Every kind that each line may have, with one answer to the question of :func:`_step`."""
    states: set[_State] = {(None, 0)}
    kinds: list[set[str]] = []
    for line in lines:
        steps = [step for state in states for step in _step(state, line, deep=deep)]
        kinds.append({kind for kind, _ in steps})
        states = {after for _, after in steps}
    return kinds


def _scan(raw: bytes) -> list[tuple[int, bytes, str]]:
    """Each line's offset, content and kind: ``text``, ``comment`` (one whole comment line), ``hidden`` or ``unsure``.

    Hidden lines are in a code block or a longer comment. sk8r has no full Markdown parser. It reads the file in every
    way that is open to doubt, and a line on which the readings disagree is unsure: never an instruction, never
    a place to write.
    """
    offsets, lines = [], []
    offset = 0
    for full in raw.splitlines(keepends=True):
        skip = len(_BOM) if offset == 0 and full.startswith(_BOM) else 0
        offsets.append(offset + skip)
        lines.append(full[skip:].rstrip(b"\r\n"))
        offset += len(full)
    readings = zip(_read(lines, deep=True), _read(lines, deep=False), strict=True)
    found = [one | other for one, other in readings]
    kinds = [next(iter(kind)) if len(kind) == 1 else "unsure" for kind in found]
    return list(zip(offsets, lines, kinds, strict=True))


def import_path(entry: PurePosixPath, target: PurePosixPath) -> str:
    """How the Claude instruction file ``entry`` names ``target``: from its own folder, with spaces escaped."""
    return posixpath.relpath(str(target), str(entry.parent)).replace(" ", "\\ ")


def imports_file(raw: bytes, name: str) -> bool:
    """Whether a ``CLAUDE.md`` holding ``raw`` imports exactly ``name``, written as :func:`import_path` does.

    Claude Code follows no import in code or comments. A doubtful case counts as no import: a second import does
    no harm, a missing one loses the instructions.
    """
    wanted = re.compile(rb"(?<!\S)@(?:\./)?" + re.escape(name.encode()) + rb"(?!\S)")
    lines = _scan(raw)
    for at, (_, line, kind) in enumerate(lines):
        if kind != "text" or not wanted.search(line):
            continue
        first = at  # where its paragraph may start: what stands before an empty line or a comment has no effect
        while first and not _EMPTY.fullmatch(lines[first - 1][1]) and lines[first - 1][2] != "comment":
            first -= 1
        last = at + 1
        while last < len(lines) and not _EMPTY.fullmatch(lines[last][1]):
            last += 1
        for found in wanted.finditer(line):
            # A heading or a list item may start a new text on any line, so each start must give the same answer.
            texts = (
                (b"\n".join([*(x[1] for x in lines[start:at]), line[: found.start()]]), line[found.start() :])
                for start in range(first, at + 1)
            )
            rest = b"\n".join(x[1] for x in lines[at + 1 : last])
            if all(_is_prose(before, after + b"\n" + rest) for before, after in texts):
                return True
    return False


def _is_prose(before: bytes, after: bytes) -> bool:
    """Whether what stands between ``before`` and ``after`` in one paragraph is surely in no code, comment or tag."""
    if before.rfind(b"<!--") > before.rfind(b"-->") or before.rfind(b"<") > before.rfind(b">"):
        return False
    if b"<" in before and _OPEN_VALUE.search(before):
        return False
    if b"`" not in before:
        return True
    if b"<" in before or b"\\" in before:
        return False  # a sign in a tag or after a backslash starts no code, and sk8r does not follow which one does
    return not any(m.start() < len(before) < m.end() for m in _CODE_SPAN.finditer(before + after))


def marker_lines(raw: bytes, start: bytes, end: bytes) -> tuple[list[int], list[int]]:
    """The offsets of the whole lines holding each marker; one in a Markdown example is not a marker."""
    if not start.startswith(b"<!--"):  # a shell script's comment lines
        found = [(m.start(), m[0].rstrip(b"\r")) for m in re.finditer(rb"^.*$", raw, re.MULTILINE)]
    else:
        found = [(offset, line) for offset, line, kind in _scan(raw) if kind == "comment"]
    return [o for o, line in found if line == start], [o for o, line in found if line == end]


def check_markers(raw: bytes, start: bytes, end: bytes) -> None:
    """Refuse a file in which a marker may be part of a Markdown example: replacing it could overwrite the example."""
    if start.startswith(b"<!--") and any(kind == "unsure" and line in (start, end) for _, line, kind in _scan(raw)):
        raise ValueError(
            f"It is not clear whether {start.decode()} is a marker or part of an example, because sk8r cannot tell where "
            "a code block or HTML element above it ends. Start and end code blocks above it at the beginning of a line, with empty "
            "lines around them, then run this again. Nothing written."
        )


def block_span(raw: bytes, start: bytes, end: bytes) -> tuple[int, int] | None:
    """The offsets of the one complete block's first marker and of its last, or ``None``."""
    starts, ends = marker_lines(raw, start, end)
    return (starts[0], ends[0]) if len(starts) == len(ends) == 1 and starts[0] < ends[0] else None


def entry_block(raw: bytes) -> bool | None:
    """Whether ``raw`` holds one complete entry block: ``None`` without markers, ``False`` when they are broken."""
    if marker_lines(raw, ENTRY_START, ENTRY_END) == ([], []):
        return None
    return block_span(raw, ENTRY_START, ENTRY_END) is not None


def line_end(raw: bytes) -> bytes:
    """The line ending most lines of ``raw`` use; a line feed for a new file."""
    return b"\r\n" if raw.count(b"\r\n") * 2 > raw.count(b"\n") else b"\n"


def check_single_name(path: Path) -> None:
    """Refuse to replace a hard-linked file: replacing it separates the two names, and undo cannot rejoin them."""
    if os.path.lexists(path) and path.lstat().st_nlink > 1:
        raise ValueError(
            f"{path} is hard-linked: the same file also has another name, and sk8r would separate the two. "
            "Replace it with its own copy, then run this again."
            + (
                " If CLAUDE.md and AGENTS.md are the same file, delete CLAUDE.md instead; sk8r creates one that "
                "imports AGENTS.md."
                if path.name in ("AGENTS.md", "CLAUDE.md")
                else ""
            )
            + " Nothing written."
        )
