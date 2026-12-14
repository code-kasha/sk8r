"""What a shell command says it will change, for sk8r-guard.

Reading a command is not running it: scripts, builds and ``python -c`` can write anything without saying so. This module
finds the targets of redirections and of the usual file commands in Bash and PowerShell, the folders a command works in,
and standalone guard passes.
"""

from __future__ import annotations

import glob
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path

from sk8r.guard import Write

UNKNOWN = "\x00"  # stands for a part of a word that only the shell can fill in
_DEPTH = 8
_GLOB_LIMIT = 1000


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


_PREFIXES = {
    "sudo",
    "command",
    "time",
    "nohup",
    "exec",
    "builtin",
    "then",
    "do",
    "else",
    "if",
    "while",
    "until",
    "!",
    "&",
}
_DELETE = {"rm", "unlink", "rmdir", "shred", "del", "erase", "rd", "ri", "remove-item"}
_MOVE = {"mv", "move", "move-item", "mi", "rename", "ren", "rename-item", "rni"}
_COPY = {"cp", "copy", "copy-item", "cpi", "install", "ln", "rsync", "scp"}
_WRITE = {"touch", "tee", "truncate", "set-content", "sc", "add-content", "ac", "out-file", "clear-content", "clc"}
_WRITE |= {"new-item", "ni", "tee-object", "export-csv", "epcsv", "mkdir", "md"}
_OUTPUT = {"curl": ("-o", "--output"), "wget": ("-O", "--output-document"), "sort": ("-o", "--output"), "tree": ("-o",)}
_OUTPUT |= dict.fromkeys(("invoke-webrequest", "iwr", "invoke-restmethod", "irm"), ("-outfile",))
_CD = {"cd", "pushd", "set-location", "sl", "push-location", "chdir"}
_GIT_CHECKOUT = {
    "switch",
    "checkout",
    "merge",
    "pull",
    "rebase",
    "reset",
    "restore",
    "stash",
    "cherry-pick",
    "revert",
    "am",
    "apply",
    "bisect",
}
# PowerShell parameters whose next word is a value, and those among them that name a file.
_PS_PATHS = {"-path", "-literalpath", "-filepath", "-destination", "-lp", "-pspath"}
_PS_VALUES = {"-value", "-encoding", "-itemtype", "-type", "-filter", "-include", "-exclude", "-name", "-newname"}
_PS_VALUES |= {"-inputobject", "-delimiter", "-width", "-erroraction", "-ea", "-target", "-stream", "-credential"}

# A value made of quoted parts and plain characters, and the assignments that use one as their whole right side.
_VALUE = r"""(?>(?:'[^']*'|"(?:[^"\\`]|\\.)*"|[^\s;&|()'"`])+)"""
_BASH_ASSIGN = re.compile(
    rf"(?:^|[;\n&|({{][ \t]*|\b(?:export|local|readonly|then|do)\s+)([A-Za-z_]\w*)\+?=({_VALUE}(?=[\s;&|)]|$))?"
)
_PS_ASSIGN = re.compile(rf"\$([A-Za-z_]\w*)\s*[-+*/]?=\s*({_VALUE}(?=\s*(?:[;\n)}}#]|$)))?")
# Commands that only give back the path they get.
_PS_SAME = r"(?:Resolve-Path|Get-Item|rvpa|gi)\s+(?:-(?:Literal)?Path\s+)?(" + _VALUE + ")"
_PS_PIPED = re.compile(
    rf"(^|[;\n{{][ \t]*)(?:{_PS_SAME}[^()|;\n]*|(\$\w+)\s*)\|\s*(?:Remove-Item|ri|rm|del|rd|rmdir|erase)\b",
    re.IGNORECASE,
)
_PS_SAME_PATHS = (
    re.compile(r"(\$[A-Za-z_]\w*)\.(?:FullName|ProviderPath|Path|PSPath)\b(?!\()", re.IGNORECASE),
    re.compile(rf"\(\s*{_PS_SAME}[^()|;\n]*\)(?:\.(?:ProviderPath|Path|FullName)\b)?", re.IGNORECASE),
    re.compile(rf"(?<==)\s*{_PS_SAME}[^()|;\n]*(?=[;\n]|$)", re.IGNORECASE),
)
_BASH_SAME = r"\$\(\s*(?:realpath|readlink\s+-f)\s+(?:--\s+)?(" + _VALUE + r")\s*\)"
_BASH_SAME_PATHS = (re.compile(f'"{_BASH_SAME}"'), re.compile(_BASH_SAME))


@dataclass
class Found:
    """What one command line would do, as far as its words say."""

    writes: list[Write] = field(default_factory=list)
    passes: list[Path | str] = field(default_factory=list)
    enrollments: list[Path] = field(default_factory=list)
    checkout: bool = False
    shell_paths: bool = False


@dataclass(frozen=True)
class _Token:
    text: str
    operator: bool = False


def shell_path(text: str, cwd: Path) -> Path | None:
    """The absolute path a word names, or ``None`` when only the shell knows."""
    if not text or UNKNOWN in text:
        return None
    if text == "~" or text.startswith(("~/", "~\\")):
        text = str(Path.home()) + text[1:]
    if sys.platform == "win32":
        if match := re.match(r"^/([A-Za-z])(/|$)", text):  # Git Bash
            text = f"{match[1]}:/{text[3:]}"
        elif text == "/tmp" or text.startswith("/tmp/"):
            text = tempfile.gettempdir() + text[4:]
    path = Path(text)
    return path if path.is_absolute() else cwd / path


class _Reader:
    """Splits a command into words and operators, following one shell's quoting."""

    def __init__(self, text: str, variables: dict[str, str], powershell: bool) -> None:
        self.text = text
        self.variables = variables
        self.powershell = powershell
        self.inner: list[str] = []  # the commands inside $( ) and backquotes
        self.at = 0

    def _until(self, close: str, opening: str = "") -> str:
        depth, start = 1, self.at
        while self.at < len(self.text):
            char = self.text[self.at]
            self.at += 1
            if char == opening:
                depth += 1
            elif char == close:
                depth -= 1
                if not depth:
                    return self.text[start : self.at - 1]
        return self.text[start:]

    def _dollar(self) -> str:
        """The value of a ``$`` expansion that starts at the current character."""
        text = self.text
        self.at += 1
        if text[self.at : self.at + 1] == "(":
            self.at += 1
            self.inner.append(self._until(")", "("))
            return UNKNOWN
        if match := re.compile(r"\{([A-Za-z_][\w:]*)\}|((?:env:)?[A-Za-z_]\w*)", re.IGNORECASE).match(text, self.at):
            self.at = match.end()
            name = match[1] or match[2]
            if self.powershell:
                if name.lower() == "null":
                    return os.devnull
                name = name.lower()
                if name.startswith("env:"):
                    return os.environ.get(name[4:].upper(), UNKNOWN)
                return self.variables.get(name, str(Path.home()) if name == "home" else UNKNOWN)
            value = self.variables.get(name, os.environ.get(name))
            return value if value is not None else str(Path.home()) if name == "HOME" else UNKNOWN
        if text[self.at : self.at + 1] in "{?!#@*$0123456789-":
            if text[self.at : self.at + 1] == "{":
                self._until("}", "{")
            else:
                self.at += 1
            return UNKNOWN
        return "$"

    def _quoted(self) -> str:
        """The inside of a double-quoted string; the opening quote is already read."""
        escape = "`" if self.powershell else "\\"
        result = ""
        while self.at < len(self.text):
            char = self.text[self.at]
            if char == '"':
                self.at += 1
                if self.powershell and self.text[self.at : self.at + 1] == '"':
                    self.at += 1
                    result += '"'
                    continue
                break
            if char == escape and (self.powershell or self.text[self.at + 1 : self.at + 2] in '$`"\\\n'):
                result += self.text[self.at + 1 : self.at + 2].strip("\n")
                self.at += 2
            elif char == "$":
                result += self._dollar()
            elif char == "`":
                self.at += 1
                self.inner.append(self._until("`"))
                result += UNKNOWN
            else:
                result += char
                self.at += 1
        return result

    def _skip_documents(self, marks: list[tuple[str, bool]]) -> None:
        """Pass over here-document bodies: they are data, not commands."""
        for mark, tabs in marks:
            while self.at < len(self.text):
                end = self.text.find("\n", self.at)
                line = self.text[self.at : end if end >= 0 else len(self.text)].rstrip("\r")
                self.at = end + 1 if end >= 0 else len(self.text)
                if (line.lstrip("\t") if tabs else line) == mark:
                    break
        marks.clear()

    def tokens(self) -> list[_Token]:
        """The words and operators, in order."""
        text, result = self.text, []
        word: str | None = None
        marks: list[tuple[str, bool]] = []
        pending: bool | None = None  # waiting for a here-document's mark; True when tabs are stripped

        def finish() -> None:
            nonlocal word, pending
            if word is None:
                return
            if pending is not None:
                marks.append((word, pending))
                pending = None
            else:
                result.append(_Token(word))
            word = None

        while self.at < len(text):
            char = text[self.at]
            if self.powershell and char == "@" and text[self.at + 1 : self.at + 2] in ("'", '"') and word is None:
                end = text.find("\n" + text[self.at + 1] + "@", self.at)
                word = text[self.at + 2 : end if end >= 0 else len(text)].lstrip("\r\n")
                self.at = end + 3 if end >= 0 else len(text)
            elif char == "'":
                self.at += 1
                word = (word or "") + self._until("'")
                while self.powershell and text[self.at : self.at + 1] == "'":
                    self.at += 1
                    word += "'" + self._until("'")
            elif char == '"':
                self.at += 1
                word = (word or "") + self._quoted()
            elif char == ("`" if self.powershell else "\\"):
                following = text[self.at + 1 : self.at + 2]
                if text[self.at + 1 : self.at + 3] == "\r\n":
                    self.at += 1
                elif following != "\n":
                    word = (word or "") + following
                self.at += 2
            elif char == "`":
                self.at += 1
                self.inner.append(self._until("`"))
                word = (word or "") + UNKNOWN
            elif char == "$":
                word = (word or "") + self._dollar()
            elif char == "#" and word is None:
                end = text.find("\n", self.at)
                self.at = end if end >= 0 else len(text)
            elif char == "\n":
                finish()
                result.append(_Token("\n", True))
                self.at += 1
                self._skip_documents(marks)
            elif char in " \t\r":
                finish()
                self.at += 1
            elif match := re.compile(r"[&*]?>>?[|&]?|<<<|<<-?|<[>&]?|&&|\|\|?|[;&()]").match(text, self.at):
                operator = match[0]
                if operator.lstrip("&*").startswith(">") and word is not None and word.isdigit():
                    word = None  # the number of a redirected stream
                finish()
                self.at = match.end()
                if operator in ("<<", "<<-") and not self.powershell:
                    pending = operator == "<<-"
                else:
                    result.append(_Token(operator, True))
            elif char in "{}" and (self.powershell or (word is None and text[self.at + 1 : self.at + 2] in " \t\n;")):
                finish()
                result.append(_Token(char, True))
                self.at += 1
            else:
                word = (word or "") + char
                self.at += 1
        finish()
        return result


def _braces(word: str) -> list[str]:
    match = re.search(r"\{([^{}]*,[^{}]*)\}", word)
    if not match:
        return [word]
    return [
        done for part in match[1].split(",") for done in _braces(word[: match.start()] + part + word[match.end() :])
    ]


class _Walk:
    """Follows one command line from folder to folder."""

    def __init__(self, cwd: Path, powershell: bool, depth: int = 0) -> None:
        self.cwd: Path | None = cwd
        self.start = cwd
        self.powershell = powershell
        self.depth = depth
        self.variables: dict[str, str] = {}
        self.found = Found(shell_paths=True)

    def note(self, word: str, kind: str = "write") -> None:
        """Record a target that can be resolved before the command runs."""
        self.found.writes.extend(Write(path, kind) for path in self.paths(word))

    def paths(self, word: str) -> list[Path]:
        """Expand a path word relative to the current folder."""
        base = self.cwd or self.start
        words = word.split(",") if self.powershell else _braces(word)
        paths: list[Path] = []
        for item in words:
            path = shell_path(item, base)
            if path is None or (self.cwd is None and not Path(item).is_absolute()):
                continue
            if str(path) == os.devnull or item.lower() in (
                "/dev/null",
                "nul",
                "/dev/stdout",
                "/dev/stderr",
                "&1",
                "&2",
            ):
                continue
            if any(char in item for char in "*?["):
                paths.extend(Path(match) for match in islice(glob.iglob(str(path), include_hidden=True), _GLOB_LIMIT))
            else:
                paths.append(path)
        return paths

    def nested(self, text: str, powershell: bool | None = None) -> None:
        """Read a command inside a command."""
        if self.depth >= _DEPTH:
            return
        walk = _Walk(self.cwd or self.start, self.powershell if powershell is None else powershell, self.depth + 1)
        walk.variables = dict(self.variables)
        walk.line(text)
        self.found.writes += walk.found.writes
        self.found.enrollments += walk.found.enrollments
        self.found.checkout |= walk.found.checkout

    def line(self, text: str) -> None:
        """Read a whole command line."""
        if self.powershell:
            text = _PS_PIPED.sub(lambda match: f"{match[1]}Remove-Item {match[2] or match[3]}", text)
        for pattern in _PS_SAME_PATHS if self.powershell else _BASH_SAME_PATHS:
            text = pattern.sub(lambda match: match[1], text)
        self._assign(text)
        reader = _Reader(text, self.variables, self.powershell)
        tokens = reader.tokens()
        standalone = not any(token.operator and token.text != "\n" for token in tokens)
        words: list[str] = []
        redirect: str | None = None
        for token in [*tokens, _Token(";", True)]:
            if not token.operator:
                if redirect is None:
                    words.append(token.text)
                elif ">" in redirect and not (redirect.endswith("&") and re.fullmatch(r"\d|-", token.text)):
                    self.note(token.text)
                redirect = None
            elif token.text[0] in "<>" or ">" in token.text:
                redirect = token.text
            else:
                self.command(words)
                words = []
                redirect = None
        if not standalone or reader.inner or sum(bool(line.strip()) for line in text.splitlines()) != 1:
            self.found.passes.clear()
        for inner in reader.inner:
            self.nested(inner)

    def _assign(self, text: str) -> None:
        """Remember the variables a command line sets once, to a value its words give."""
        seen: set[str] = set()
        repeated: set[str] = set()
        for match in (_PS_ASSIGN if self.powershell else _BASH_ASSIGN).finditer(text):
            name = match[1].lower() if self.powershell else match[1]
            if name in seen:
                repeated.add(name)
            seen.add(name)
            value = _Reader(match[2] or "", self.variables, self.powershell).tokens()
            self.variables[name] = value[0].text if len(value) == 1 and not value[0].operator else UNKNOWN
        # The words are read together, so which of several values counts where isn't known.
        self.variables.update(dict.fromkeys(repeated, UNKNOWN))

    def command(self, words: list[str]) -> None:
        """Read one simple command."""
        while words:
            if not self.powershell and re.match(r"^[A-Za-z_]\w*=", words[0]):
                words = words[1:]
            elif self.powershell and len(words) > 1 and words[1] == "=":
                words = words[2:]
            elif words[0].lower() in _PREFIXES:
                words = words[1:]
            elif words[:2] in (["uv", "run"], ["poetry", "run"], ["pipx", "run"]) and len(words) > 2:
                words = words[2:]
                while len(words) > 1 and words[0].startswith("-"):
                    words = words[1:]
            elif words[0] == "env" and len(words) > 1:
                words = [word for word in words[1:] if not word.startswith("-")]
            else:
                break
        if not words:
            return
        name = re.split(r"[/\\]", words[0])[-1].lower()
        name = re.sub(r"\.(exe|cmd|bat|ps1)$", "", name)
        self._run(name, words[1:])

    def _run(self, name: str, args: list[str]) -> None:
        if name in _CD:
            target = next((arg for arg in args if not arg.startswith("-")), "~")
            self.cwd = shell_path(target, self.cwd or self.start)
            if self.cwd is not None:
                self.found.writes.append(Write(self.cwd, "enter"))
        elif name in ("bash", "sh", "zsh", "dash") and (script := _after(args, r"-\w*c")) is not None:
            self.nested(script, False)
        elif name in ("pwsh", "powershell") and (script := _after(args, r"(?i)-c(ommand)?", rest=True)) is not None:
            self.nested(script, True)
        elif name == "cmd" and (script := _after(args, r"(?i)/[ck]", rest=True)) is not None:
            self.nested(script, False)
        elif name == "git":
            self._git(args)
        elif name == "sk8r" and args[:2] == ["pack", "init"]:
            base = self.cwd or self.start
            target = _value(args, ("--project",))
            if folder := shell_path(target[0], base) if target else base:
                self.found.enrollments.append(folder)
        elif name == "sk8r" and len(args) == 3 and args[:2] == ["guard", "allow"]:
            target = args[2] if args[2] == "rules" else shell_path(args[2], self.cwd or self.start)
            if target is not None:
                self.found.passes.append(target)
        else:
            self._writes(name, args)

    def _writes(self, name: str, args: list[str]) -> None:
        if name not in _DELETE | _MOVE | _COPY | _WRITE | _OUTPUT.keys() | {"sed", "perl", "uniq", "dd"}:
            return
        named, plain = self._arguments(args)
        if sys.platform == "win32" and name in {"del", "erase", "rd", "rmdir"}:
            plain = [arg for arg in plain if arg.lower() not in ("/s", "/q", "/f", "/p", "/a")]
        if name in _DELETE:
            for arg in (*named.get("-path", []), *plain):
                self.note(arg, "delete")
        elif name in _MOVE:
            destination = named.get("-destination", []) or _value(args, ("-t", "--target-directory"))
            target = destination or plain[-1:]
            sources = named.get("-path", []) or (
                [arg for arg in plain if arg not in destination] if destination else plain[:-1]
            )
            if name in ("rename", "ren", "rename-item", "rni"):
                sources = named.get("-path", []) or plain[:1]
                folder = (shell_path(sources[0], self.cwd or self.start) if sources else None) or self.start
                target = [str(folder.parent / new) for new in (named.get("-newname", []) or plain[1:2])]
            for arg in sources:
                self.note(arg, "delete")
            self._into(sources, target)
        elif name in _COPY:
            target = named.get("-destination", []) or _value(args, ("-t", "--target-directory")) or plain[-1:]
            self._into([arg for arg in (*named.get("-path", []), *plain) if arg not in target], target)
        elif name in _WRITE:
            base = named.get("-path", []) or (
                plain[:1] if name not in ("touch", "tee", "truncate", "mkdir", "md") else plain
            )
            for arg in base:
                names = named.get("-name", []) if name in ("new-item", "ni") else []
                for item in [f"{arg}/{new}" for new in names] or [arg]:
                    self.note(item)
            if not base:
                for new in named.get("-name", []):
                    self.note(new)
        elif name in ("sed", "perl") and any(re.match(r"-\w*i|--in-place", arg) for arg in args):
            for arg in plain:
                path = shell_path(arg, self.cwd or self.start)
                if path is not None and (path.exists() or "*" in arg):
                    self.note(arg)
        elif name == "uniq" and len(plain) > 1:
            self.note(plain[1])
        elif name == "dd":
            for arg in args:
                if arg.startswith("of="):
                    self.note(arg[3:])
        elif name in _OUTPUT:
            for arg in _value(args, _OUTPUT[name]):
                self.note(arg)

    def _into(self, sources: list[str], targets: list[str]) -> None:
        """A copy or move into a folder writes the files' own names there."""
        for target in targets:
            for path in self.paths(target):
                if path.is_dir():
                    names = [source.name for word in sources for source in self.paths(word)]
                    # When only the shell knows the sources, the folder itself still says which project is written.
                    self.found.writes.extend(Write(path / name) for name in names or [""])
                else:
                    self.found.writes.append(Write(path))

    def _arguments(self, args: list[str]) -> tuple[dict[str, list[str]], list[str]]:
        """PowerShell's named values, and the plain words."""
        named: dict[str, list[str]] = {}
        plain: list[str] = []
        index, only_words = 0, False
        while index < len(args):
            arg, lower = args[index], args[index].lower()
            if arg == "--" and not only_words:
                only_words = True
            elif self.powershell and lower in _PS_PATHS | _PS_VALUES and index + 1 < len(args):
                index += 1
                group = "-path" if lower in _PS_PATHS and lower != "-destination" else lower
                named.setdefault(group, []).append(args[index])
            elif only_words or arg == "-" or not arg.startswith("-"):
                plain.append(arg)
            index += 1
        return named, plain

    def _git(self, args: list[str]) -> None:
        before = self.cwd
        while args and args[0].startswith("-"):
            if args[0] == "-C" and len(args) > 1:
                self.cwd = shell_path(args[1], self.cwd or self.start)
                args = args[2:]
            else:
                args = args[2:] if args[0] in ("-c", "--git-dir", "--work-tree") else args[1:]
        action, rest = (args[0], args[1:]) if args else ("status", [])
        self.found.checkout |= action in _GIT_CHECKOUT
        _, plain = self._arguments(rest)
        if action in ("rm", "mv") and "--cached" not in rest:
            for arg in plain if action == "rm" else plain[:-1]:
                self.note(arg, "delete")
            if action == "mv":
                self._into(plain[:-1], plain[-1:])
        elif action == "restore" and not ({"--staged", "-S"} & set(rest) and not {"--worktree", "-W"} & set(rest)):
            for arg in plain:
                path = shell_path(arg, self.cwd or self.start)
                if path is not None and not path.is_dir():
                    self.note(arg)
        elif action == "checkout" and "--" in rest:
            for arg in rest[rest.index("--") + 1 :]:
                path = shell_path(arg, self.cwd or self.start)
                if path is not None and not path.is_dir():
                    self.note(arg)
        if self.cwd is not None and self.cwd != before:
            self.found.writes.append(Write(self.cwd, "enter"))
        self.cwd = before


def _after(args: list[str], option: str, *, rest: bool = False) -> str | None:
    for index, arg in enumerate(args[:-1]):
        if re.fullmatch(option, arg):
            return " ".join(args[index + 1 :]) if rest else args[index + 1]
    return None


def _value(args: list[str], options: tuple[str, ...]) -> list[str]:
    """The values given to any of ``options``, in their separate and joined forms."""
    values = []
    for index, arg in enumerate(args):
        for option in options:
            if (arg == option or arg.lower() == option) and index + 1 < len(args):
                values.append(args[index + 1])
            elif option.startswith("--") and arg.startswith(option + "="):
                values.append(arg[len(option) + 1 :])
            elif not option.startswith("--") and len(option) == 2 and arg.startswith(option) and len(arg) > 2:
                values.append(arg[2:])
    return values


def read_command(command: str, cwd: Path, *, powershell: bool = False) -> Found:
    """Say what ``command``, run in ``cwd``, names as its targets."""
    walk = _Walk(cwd, powershell)
    walk.line(command)
    return walk.found
