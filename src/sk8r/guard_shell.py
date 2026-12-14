"""What a shell command says it will change, for sk8r-guard.

Reading a command is not running it: scripts, builds and ``python -c`` can write anything without saying so. This module
finds the targets of redirections and of the usual file commands in Bash and PowerShell, the folders a command works in,
and whether every part of it only reads. Anything it doesn't recognise is reported as entering the folder, never as safe.
"""

from __future__ import annotations

import glob
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from sk8r.guard import Write

UNKNOWN = "\x00"  # stands for a part of a word that only the shell can fill in
_DEPTH = 8
_GLOB_LIMIT = 1000
OWNER_ACTIONS = ("approve", "restore", "forget", "uninstall")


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
_READ = _words(
    "ls cat head tail grep egrep fgrep rg pwd echo printf wc cut tr diff cmp stat file du df which "
    "type date true false test [ [[ cd pushd popd sleep basename dirname realpath readlink jq whoami "
    "fi done esac set-location sl get-content gc get-childitem gci dir select-object select where-object "
    "where ? select-string sls test-path resolve-path measure-object measure format-table ft format-list "
    "fl write-output write-host get-location gl convertfrom-json convertto-json sort-object get-item gi "
    "get-command gcm get-date out-string out-null split-path join-path "
)
_GIT_READ = _words(
    "status log diff show rev-parse ls-files ls-tree ls-remote blame grep cat-file describe merge-base "
    "shortlog for-each-ref rev-list "
)
_SK8R_READ = {"status", "guide", "doctor", "brief", "--version", "--help", "-h"}
_DELETE = {"rm", "unlink", "rmdir", "shred", "del", "erase", "rd", "ri", "remove-item"}
_MOVE = {"mv", "move", "move-item", "mi", "rename", "ren", "rename-item", "rni"}
_COPY = {"cp", "copy", "copy-item", "cpi", "install", "ln", "rsync", "scp"}
_WRITE = {"touch", "tee", "truncate", "set-content", "sc", "add-content", "ac", "out-file", "clear-content", "clc"}
_WRITE |= {"new-item", "ni", "tee-object", "export-csv", "epcsv"}
_FOLDER = {"mkdir", "md"}
_OUTPUT = {"curl": ("-o", "--output"), "wget": ("-O", "--output-document"), "sort": ("-o", "--output"), "tree": ("-o",)}
_OUTPUT |= dict.fromkeys(("invoke-webrequest", "iwr", "invoke-restmethod", "irm"), ("-outfile",))
_CD = {"cd", "pushd", "set-location", "sl", "push-location", "chdir"}
# PowerShell parameters whose next word is a value, and those among them that name a file.
_PS_PATHS = {"-path", "-literalpath", "-filepath", "-destination", "-lp", "-pspath"}
_PS_VALUES = {"-value", "-encoding", "-itemtype", "-type", "-filter", "-include", "-exclude", "-name", "-newname"}
_PS_VALUES |= {"-inputobject", "-delimiter", "-width", "-erroraction", "-ea", "-target", "-stream", "-credential"}


@dataclass
class Found:
    """What one command line would do, as far as its words say."""

    writes: list[Write] = field(default_factory=list)
    read_only: bool = True
    owner_action: str | None = None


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
        self.found = Found()

    def note(self, word: str, kind: str = "write") -> None:
        """Record a target; one that only the shell can resolve still counts as entering the folder."""
        base = self.cwd or self.start
        words = word.split(",") if self.powershell else _braces(word)
        for item in words:
            path = shell_path(item, base)
            if path is None or (self.cwd is None and not Path(item).is_absolute()):
                self.enter()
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
                for index, match in enumerate(glob.iglob(str(path), include_hidden=True)):
                    if index >= _GLOB_LIMIT:
                        break
                    self.found.writes.append(Write(Path(match), kind))
                self.found.writes.append(Write(path.parent, "enter"))
            else:
                self.found.writes.append(Write(path, kind))

    def enter(self, word: str | None = None) -> None:
        """Record that the command may change something in a folder."""
        base = self.cwd or self.start
        path = shell_path(word, base) if word is not None else base
        if path is not None:
            self.found.writes.append(Write(path, "enter"))

    def nested(self, text: str, powershell: bool | None = None) -> None:
        """Read a command inside a command."""
        if self.depth >= _DEPTH:
            self.found.read_only = False
            return
        walk = _Walk(self.cwd or self.start, self.powershell if powershell is None else powershell, self.depth + 1)
        walk.variables = dict(self.variables)
        walk.line(text)
        self.found.writes += walk.found.writes
        self.found.read_only &= walk.found.read_only
        self.found.owner_action = self.found.owner_action or walk.found.owner_action

    def line(self, text: str) -> None:
        """Read a whole command line."""
        # Variables set earlier in the line count, so it is read one statement at a time.
        reader = _Reader(text, self.variables, self.powershell)
        for name, value in re.findall(r"(?:^|[;\n&]\s*)([A-Za-z_]\w*)=([^\s;&|$`'\"]+)", text):
            self.variables.setdefault(name, value)
        for name, value in re.findall(r"\$([A-Za-z_]\w*)\s*=\s*['\"]([^'\"$`]+)['\"]", text):
            self.variables.setdefault(name.lower(), value)
        words: list[str] = []
        redirect: str | None = None
        for token in [*reader.tokens(), _Token(";", True)]:
            if not token.operator:
                if redirect is None:
                    words.append(token.text)
                elif ">" in redirect and not (redirect.endswith("&") and re.fullmatch(r"\d|-", token.text)):
                    self.found.read_only &= token.text.lower() in ("/dev/null", os.devnull, "nul")
                    self.note(token.text)
                redirect = None
            elif token.text[0] in "<>" or ">" in token.text:
                redirect = token.text
            else:
                self.command(words)
                words = []
                redirect = None
        for inner in reader.inner:
            self.nested(inner)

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
        found = self.found
        if name in _CD:
            target = next((arg for arg in args if not arg.startswith("-")), "~")
            base = self.cwd or self.start
            self.cwd = shell_path(target, base)
        elif name in ("bash", "sh", "zsh", "dash") and (script := _after(args, r"-\w*c")) is not None:
            self.nested(script, False)
        elif name in ("pwsh", "powershell") and (script := _after(args, r"(?i)-c(ommand)?", rest=True)) is not None:
            self.nested(script, True)
        elif name == "cmd" and (script := _after(args, r"(?i)/[ck]", rest=True)) is not None:
            self.nested(script, False)
        elif name == "eval":
            self.nested(" ".join(args))
        elif name == "xargs":
            found.read_only = False
            self.enter()
            self.command([arg for arg in args if not arg.startswith("-")])
        elif name == "git":
            self._git(args)
        elif name == "sk8r" or (name in ("python", "python3", "py") and args[:2] == ["-m", "sk8r"]):
            self._sk8r(args[2:] if name != "sk8r" else args)
        elif (
            name in _READ
            or (name == "find" and not any(re.match(r"-(delete|exec|ok|fprint|fls)", a) for a in args))
            or (name == "uniq" and len(self._arguments(args)[1]) < 2)
            or (name == "sort" and not any(arg.startswith(("-o", "--output")) for arg in args))
        ):
            return
        elif name == "sed" and not any(re.match(r"-\w*i|--in-place", arg) for arg in args):
            found.read_only &= not any(re.search(r"(^|[;}\s/])w\s", arg) for arg in args)
            if not found.read_only:
                self.enter()
        else:
            found.read_only = False
            self._writes(name, args)

    def _writes(self, name: str, args: list[str]) -> None:
        named, plain = self._arguments(args)
        if name in _DELETE:
            for arg in (*named.get("-path", []), *plain):
                self.note(arg, "delete")
        elif name in _MOVE:
            target = named.get("-destination", []) or plain[-1:]
            sources = named.get("-path", []) or (plain if named.get("-destination") else plain[:-1])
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
            base = named.get("-path", []) or (plain[:1] if name not in ("touch", "tee", "truncate") else plain)
            for arg in base:
                names = named.get("-name", []) if name in ("new-item", "ni") else []
                for item in [f"{arg}/{new}" for new in names] or [arg]:
                    self.note(item)
            if not base:
                for new in named.get("-name", []):
                    self.note(new)
        elif name in _FOLDER:
            for arg in plain:
                self.enter(arg)
        elif name in ("sed", "perl"):
            for arg in plain:
                path = shell_path(arg, self.cwd or self.start)
                if path is not None and (path.exists() or "*" in arg):
                    self.note(arg)
        elif name == "uniq":
            self.note(plain[1])
        elif name == "dd":
            for arg in args:
                if arg.startswith("of="):
                    self.note(arg[3:])
        elif name in _OUTPUT:
            for arg in _value(args, _OUTPUT[name]):
                self.note(arg)
        else:
            for arg in plain:
                path = shell_path(arg, self.cwd or self.start)
                if path is not None and re.search(r"[/\\]|^~", arg) and path.exists():
                    self.enter(arg)
        self.enter()

    def _into(self, sources: list[str], targets: list[str]) -> None:
        """A copy or move into a folder writes the files' own names there."""
        for target in targets:
            path = shell_path(target, self.cwd or self.start)
            if path is not None and path.is_dir():
                for source in sources:
                    own_name = re.split(r"[/\\]", source.rstrip("/\\"))[-1]
                    self.note(target.rstrip("/") + "/" + own_name)
                self.enter(target)
            else:
                self.note(target)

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
        if action not in _GIT_READ or any(arg.startswith("--output") for arg in rest):
            self.found.read_only = False
            _, plain = self._arguments(rest)
            if action in ("rm", "mv") and "--cached" not in rest:
                for arg in plain if action == "rm" else plain[:-1]:
                    self.note(arg, "delete")
                if action == "mv":
                    self._into(plain[:-1], plain[-1:])
            elif action == "restore" and not ({"--staged", "-S"} & set(rest) and not {"--worktree", "-W"} & set(rest)):
                for arg in plain:
                    path = shell_path(arg, self.cwd or self.start)
                    if path is not None and not path.is_dir():  # `git restore .` is found out afterwards
                        self.note(arg)
            elif action == "checkout" and "--" in rest:
                for arg in rest[rest.index("--") + 1 :]:
                    path = shell_path(arg, self.cwd or self.start)
                    if path is not None and not path.is_dir():
                        self.note(arg)
            self.enter()
        self.cwd = before

    def _sk8r(self, args: list[str]) -> None:
        if args[:1] == ["guard"]:
            action = next((arg for arg in args[1:] if not arg.startswith("-")), "status")
            if action in OWNER_ACTIONS:
                self.found.owner_action = action
            if action not in ("status", "check"):
                self.found.read_only = False
                self.enter()
        elif not args or args[0] not in _SK8R_READ:
            self.found.read_only = False
            self.enter()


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
