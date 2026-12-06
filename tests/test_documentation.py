# Guard the guides against broken local links and missing CLI documentation. For a missing option,
# describe it on the page for its command, or in the shared-options section if it works across commands.
import argparse
import html
import re
import unittest
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote, urlsplit

from support import TempDirTestCase, run_cli

from sk8r.cli import build_parser

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_DOCS = "/code-kasha/sk8r/blob/main/docs/"
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?\s*$")
COMMENT_OR_CODE = re.compile(r"(?P<ticks>`+)(?!`).+?(?<!`)(?P=ticks)(?!`)|<!--(?:.*?-->|.*$)")
DESTINATION = r"(?:<([^>]+)>|((?:\\.|[^\s()]+|\([^\s()]*\))+))"
# Look ahead so a linked image contributes both of its destinations.
LINK = re.compile(r"(?<!\\)(?=\[(?:[^\[\]\n]|\[[^\[\]\n]*\]\([^\n]*?\))*\]\(\s*" + DESTINATION + ")")
REFERENCE = re.compile(r"^ {0,3}\[[^\]^][^\]]*\]:\s*" + DESTINATION)
HTML_LINK = re.compile(r"<(?:a|img)\b[^>]*?\b(?:href|src)\s*=\s*(['\"])(.*?)\1", re.IGNORECASE)
HTML_ANCHOR = re.compile(r"<\w+\b[^>]*?\b(?:id|name)\s*=\s*(['\"])(.*?)\1", re.IGNORECASE)
OPTION = re.compile(r"(?<![\w-])(?:--[a-z][\w-]*|-[a-zA-Z])\b")
GLOBAL_OPTION = re.compile(r"\bglobal\s+`([^`]+)`")

Command = tuple[str, ...]
Options = set[frozenset[str]]


def markdown_lines(markdown: str) -> Iterator[tuple[int, str, bool]]:
    """Yield source lines without comments, marking the contents of fenced examples."""
    fence = ""
    in_comment = False
    for number, line in enumerate(markdown.splitlines(), 1):
        if in_comment:
            _, end, line = line.partition("-->")
            if not end:
                continue
            in_comment = False
        marker = FENCE.match(line)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
            else:
                yield number, line, True
        elif marker:
            fence = marker[1]
        else:
            for match in COMMENT_OR_CODE.finditer(line):
                if not match["ticks"] and not match[0].endswith("-->"):
                    in_comment = True
            yield number, COMMENT_OR_CODE.sub(lambda match: match[0] if match["ticks"] else "", line), False


def rendered_lines(markdown: str) -> Iterator[tuple[int, str]]:
    for number, line, fenced in markdown_lines(markdown):
        if not fenced:
            yield number, line


def anchors(markdown: str) -> set[str]:
    headings: set[str] = set()
    custom: set[str] = set()
    previous = ""
    for _, line in rendered_lines(markdown):
        custom.update(html.unescape(match[2]) for match in HTML_ANCHOR.finditer(COMMENT_OR_CODE.sub("", line)))
        heading = HEADING.match(line)
        setext = previous.strip() and re.fullmatch(r" {0,3}(?:=+|-+)\s*", line)
        if heading or setext:
            title = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", heading[2] if heading else previous)
            title = html.unescape(re.sub(r"<[^>]+>|(?<!\w)_+|_+(?!\w)", "", title)).strip().lower()
            slug = re.sub(r"[^\w -]", "", title).replace(" ", "-")
            unique = slug
            suffix = 0
            while unique in headings:
                suffix += 1
                unique = f"{slug}-{suffix}"
            headings.add(unique)
            previous = ""
        else:
            previous = line
    return headings | custom


def local_links(markdown: str) -> Iterator[tuple[int, str]]:
    for number, line in rendered_lines(markdown):
        # Keep inline-code labels, but do not mistake example links inside code spans for real links.
        visible = COMMENT_OR_CODE.sub("code", line)
        for pattern in (LINK, REFERENCE):
            for match in pattern.finditer(visible):
                yield number, match[1] or match[2]
        yield from ((number, match[2]) for match in HTML_LINK.finditer(visible))


def link_target(root: Path, source: Path, destination: str) -> tuple[Path, str] | None:
    url = urlsplit(html.unescape(re.sub(r"\\([()])", r"\1", destination)))
    path = unquote(url.path)
    if url.scheme or url.netloc:
        if (url.scheme, url.netloc) != ("https", "github.com") or not path.startswith(PUBLIC_DOCS):
            return None
        path = "/docs/" + path.removeprefix(PUBLIC_DOCS)
    base = root if path.startswith("/") else source.parent
    return (base / path.lstrip("/") if path else source).resolve(), unquote(url.fragment)


def link_problems(root: Path, pages: dict[Path, str]) -> Iterator[str]:
    targets = {page: anchors(markdown) for page, markdown in pages.items()}
    for page, markdown in pages.items():
        for number, destination in local_links(markdown):
            link = link_target(root, page, destination)
            if link is None:
                continue
            target, fragment = link
            location = f"{page.relative_to(root).as_posix()}:{number}"
            if not target.is_relative_to(root) or not target.exists():
                yield f"{location}: missing repository path in {destination!r}"
            elif fragment and target.is_file() and target.suffix.lower() == ".md":
                if target not in targets:
                    targets[target] = anchors(target.read_text(encoding="utf-8"))
                if fragment not in targets[target]:
                    yield f"{location}: missing anchor in {destination!r}"


def cli_pages(parser: argparse.ArgumentParser, command: Command = ()) -> Iterator[tuple[list[Command], Options]]:
    # Walk argparse's structure instead of reading help columns, which wrap differently by platform.
    options = {
        frozenset(action.option_strings)
        for action in parser._actions
        if action.option_strings and action.help != argparse.SUPPRESS
    }
    shared = [command]
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                yield from cli_pages(child, (*command, name))
        elif not action.option_strings and (action.dest.endswith("_action") or action.dest == "adapter"):
            # Some actions still share their parent's parser, such as `pack init` and `hook show`.
            shared.extend((*command, name) for name in action.choices or ())
    yield shared, options


def documented_cli(documents: list[str], commands: set[Command]) -> tuple[set[Command], dict[Command, set[str]]]:
    names = sorted((" ".join(command) for command in commands if command), key=len, reverse=True)
    alternatives = "|".join(map(re.escape, names))
    full = re.compile(r"(?<![\w./-])sk8r\s+(?:(" + alternatives + r")(?![\w.-])|(?=--))")
    short = re.compile(r"`(" + alternatives + r")(?![\w.-])(?=\s+--|[^`]*`)")
    mentioned: set[Command] = set()
    options: dict[Command, set[str]] = defaultdict(set)
    for document in documents:
        sections: dict[int, set[Command]] = {}
        paragraph: set[Command] = set()
        for _, line, fenced in markdown_lines(document):
            # Fenced examples count as examples, but not as prose or headings for subsequent lines.
            heading = HEADING.match(line) if not fenced else None
            if not line.strip() or heading:
                paragraph.clear()
            matches = sorted([*full.finditer(line), *short.finditer(line)], key=lambda match: match.start())
            here = {tuple((match[1] or "").split()) for match in matches}
            if heading:
                level = len(heading[1])
                sections = {depth: scope for depth, scope in sections.items() if depth < level}
                sections[level] = here - {()}
            elif not fenced and not paragraph and sections and len(here - {()}) == 1:
                # A topic heading may name no command, with the opening paragraph introducing it.
                level = next(reversed(sections))
                if not sections[level]:
                    sections[level] = here - {()}
            mentioned.update(here)
            for index, match in enumerate(matches):
                stop = matches[index + 1].start() if index + 1 < len(matches) else len(line)
                command = tuple((match[1] or "").split())
                options[command].update(OPTION.findall(line[match.end() : stop]))
            for global_option in GLOBAL_OPTION.findall(line):
                options[()].update(OPTION.findall(global_option))
            if not fenced:
                # A standalone option in prose can refer to the one command named in its paragraph or heading.
                scope = (here - {()}) or paragraph
                if not here and len(scope) != 1:
                    scope = next((scope for scope in reversed(sections.values()) if scope), set())
                if len(scope) == 1:
                    stop = matches[0].start() if matches else len(line)
                    options[next(iter(scope))].update(OPTION.findall(line[:stop]))
                paragraph.update(here - {()})
    return mentioned, options


class DocumentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pages = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
        cls.pages = {page: page.read_text(encoding="utf-8") for page in pages}

    def test_links_and_anchors(self):
        problems = list(link_problems(ROOT, self.pages))
        if problems:
            self.fail("\n".join(problems))

    def test_cli_commands_and_options_are_documented(self):
        cli = list(cli_pages(build_parser()))
        commands = {command for group, _ in cli for command in group}
        documents = list(self.pages.values())
        mentioned, documented = documented_cli(documents, commands)
        general_help = any("sk8r <command> --help" in line for page in documents for _, line in rendered_lines(page))
        reference = self.pages[ROOT / "docs/reference.md"]
        _, _, shared_section = reference.partition("\n## Options every command takes\n")
        shared_section = shared_section.partition("\n## ")[0]
        shared = set(re.findall(r"(?m)^- `(--[a-z][\w-]*)(?:[ `])", shared_section))
        problems: list[str] = []
        for command in sorted(commands):
            name = " ".join(("sk8r", *command))
            code, _, error = run_cli(*command, "--help")
            self.assertEqual(code, 0, f"{name} --help: {error}")
            if command and not any(other[: len(command)] == command for other in mentioned):
                problems.append(f"No documentation for {name}")
        for group, options in cli:
            # Actions sharing a parser share its options, so explain each option once in that command family.
            described = set().union(*(documented[command] for command in group))
            name = " ".join(("sk8r", *group[0]))
            for spellings in sorted(options, key=lambda group: sorted(group)):
                if general_help and "--help" in spellings:
                    continue
                if not spellings & (described | shared):
                    problems.append(f"No documentation for {name} {', '.join(sorted(spellings))}")
        if problems:
            self.fail("\n".join(problems))


class DocumentationCheckTests(TempDirTestCase):
    def test_reports_broken_links_with_source_lines(self):
        readme = self.tmp / "README.md"
        guide = self.tmp / "docs" / "my guide.md"
        guide.parent.mkdir()
        pages = {
            readme: (
                "# Start here\n"
                "[Start](#start-here) and [Custom][guide]\n"
                "[guide]: <docs/my guide.md#custom>\n"
                "[Second](https://github.com/code-kasha/sk8r/blob/main/docs/my%20guide.md#café-1)\n"
                "[Bad path](/docs/missing.md)\n"
                "[Bad anchor](docs/my%20guide.md#example-only)\n"
                "[External](https://example.com/docs/missing.md)\n"
                "`[Inline example](missing.md)` <!-- [Comment](missing.md)\n"
                "[Continued comment](missing.md) -->\n"
                "[![Bad image](missing.png)](https://example.com/)\n"
            ),
            guide: "# Café!\n## `Café`\n<a name='custom'></a>\n~~~markdown\n# Example only\n[Ignored](no.md)\n~~~\n",
        }
        for path, markdown in pages.items():
            path.write_text(markdown, encoding="utf-8")
        self.assertEqual(
            list(link_problems(self.tmp, pages)),
            [
                "README.md:5: missing repository path in '/docs/missing.md'",
                "README.md:6: missing anchor in 'docs/my%20guide.md#example-only'",
                "README.md:10: missing repository path in 'missing.png'",
            ],
        )

    def test_matches_documented_options_to_their_commands(self):
        commands = {(), ("start",), ("checkpoint",), ("checkpoint", "save"), ("checkpoint", "switch")}
        markdown = """## `sk8r start`

`--dry-run` shows the launch plan.

## `sk8r checkpoint save`

```text
sk8r checkpoint save copy --note example
```

<!-- `sk8r checkpoint switch --note` is a draft. -->
"""
        mentioned, options = documented_cli([markdown], commands)
        self.assertEqual(mentioned, {("start",), ("checkpoint", "save")})
        self.assertEqual(options[("start",)], {"--dry-run"})
        self.assertEqual(options[("checkpoint", "save")], {"--note"})
        self.assertFalse(options[("checkpoint", "switch")])
