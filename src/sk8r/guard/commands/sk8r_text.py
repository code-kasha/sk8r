"""
Written by: GPT-6.3 Astra
Reviewed by: Claude Opus 5.6
Date: 2026-12-31
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from sk8r.core.programs import find_program

_FIELDS = {
    "commit": ({"-m", "--message"}, {"--path", "--author-email", "--author-name"}, {"--yes", "--dry-run"}),
    "handoff write": ({"--summary", "--next", "--notes"}, {"--from", "--to", "--ref", "--branch", "--head"}, set()),
    "pulse set": ({"--in-progress", "--next"}, set(), {"--clear-in-progress", "--clear-next"}),
    "log append": (set(), {"--actor"}, set()),
}
_START = re.compile(r"sk8r (commit|handoff write|pulse set|log append) +")
_TOKEN = re.compile(r"""(?:[A-Za-z0-9_./:-]+|"[A-Za-z0-9_.,: '?/();&+=#*@\[\]<>|-]+"|'[A-Za-z0-9_.,: ?/-]+')(?: +|$)""")


def _external_program(cwd: Path, root: Path) -> bool:
    names = {"sk8r"}
    if os.name == "nt":
        extensions = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").lower().split(";")
        if ".exe" not in extensions or any(not re.fullmatch(r"\.[a-z0-9]+", ext) for ext in extensions if ext):
            return False
        names.update("sk8r" + ext for ext in (*extensions, ".ps1", ".cmd", ".bat", ".com"))
    if any(os.path.lexists(folder / name) for folder in (cwd, root) for name in names):
        return False
    for raw in os.environ.get("PATH", "").split(os.pathsep):
        folder = Path(raw.strip('"'))
        if not folder.is_absolute():
            folder = cwd / folder
        found = {name for name in names if os.path.lexists(folder / name)}
        if not found:
            continue
        expected = "sk8r.exe" if os.name == "nt" else "sk8r"
        if found != {expected}:
            return False
        candidate = folder / expected
        selected = find_program("sk8r", project=root, suffixes=(".exe",))
        return bool(selected and Path(selected) == candidate and not candidate.resolve().is_relative_to(root))
    return False


def mask_literal_text(command: str, cwd: Path | None, root: Path | None) -> str:
    start = _START.match(command)
    if not start or not cwd or not root or not cwd.is_relative_to(root) or len(command) > 8192:
        return command
    verb = start[1]
    text, values, switches = _FIELDS[verb]
    args = []
    pos = start.end()
    while pos < len(command):
        token = _TOKEN.match(command, pos)
        if not token:
            return command
        args.append(token[0].rstrip())
        pos = token.end()
    index = 0
    masked = False
    while index < len(args):
        flag = args[index]
        if flag in switches or flag == "--json":
            index += 1
            continue
        if flag in text or flag in values:
            index += 1
            if index == len(args) or args[index].strip("'\"").startswith("-"):
                return command
            is_text = flag in text
        elif verb == "log append" and not masked and not flag.strip("'\"").startswith("-"):
            is_text = True
        else:
            return command
        if is_text:
            args[index] = "message"
            masked = True
        index += 1
    if masked and _external_program(cwd, root):
        return start[0] + " ".join(args)
    return command
