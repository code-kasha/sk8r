"""Translate hook events into local measurements without emitting hook context."""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from itertools import islice
from pathlib import Path
from time import monotonic

from sk8r import budget, context
from sk8r.context_hook import _absolute, _is_subagent, _session

HOOK_COMMAND = "sk8r-cost-hook"
_INPUT_BYTES = 1024 * 1024
_FILE_BYTES = 256 * 1024
_IMPORT = re.compile(r"(?m)^\s*@([^\s`]+)")
_LINE_RANGE = re.compile(r"(\d+)(?:,(\d+))?p")
_SHELL_TOOLS = {"Bash", "PowerShell", "exec_command", "run_command"}


def _measurement(
    path: Path, root: Path, *, start: int = 1, limit: int | None = None, estimated: bool = False, deadline: float
) -> budget.Measurement | None:
    info = path.stat()
    if not path.is_file():
        return None
    name = Path(os.path.relpath(path, root)).as_posix()
    if limit is None and start == 1:
        return {"kind": "read", "path": name, "scope": "whole", "bytes": info.st_size, "estimated": estimated}
    if start < 1 or (limit is not None and limit <= 0):
        return None
    line, size = 1, 0
    end = start + limit - 1 if limit is not None else None
    unfinished = False
    with path.open("rb") as stream:
        while end is None or line <= end:
            if monotonic() >= deadline:
                return None
            chunk = stream.readline(64 * 1024)
            if not chunk:
                break
            if line >= start:
                size += len(chunk)
            unfinished = not chunk.endswith(b"\n")
            if not unfinished:
                line += 1
        stop = line if unfinished else line - 1
        whole = start == 1 and not stream.peek(1)
    if start > stop:
        return None
    scope = "whole" if whole else f"lines {start}-{stop}"
    return {"kind": "read", "path": name, "scope": scope, "bytes": size, "estimated": estimated}


def _startup(tool: str, cwd: Path, root: Path, deadline: float) -> list[budget.Measurement]:
    ancestors = (cwd, *cwd.parents)
    follow_imports = False
    if tool == "claude":
        claude_files = [folder / "CLAUDE.md" for folder in ancestors if (folder / "CLAUDE.md").is_file()]
        follow_imports = bool(claude_files)
        pending = [(path, 0) for path in claude_files or [folder / "AGENTS.md" for folder in ancestors]]
    elif tool == "agy":
        git_root = next((folder for folder in ancestors if (folder / ".git").exists()), cwd)
        pending = [
            (folder / name, 0)
            for folder in reversed(ancestors)
            if folder.is_relative_to(git_root)
            for name in ("AGENTS.md", "GEMINI.md")
        ]
    else:
        git_root = next((folder for folder in ancestors if (folder / ".git").exists()), cwd)
        pending = [(folder / "AGENTS.md", 0) for folder in reversed(ancestors) if folder.is_relative_to(git_root)]
    seen = set()
    result = []
    for path, depth in islice(iter(pending), 100):
        if monotonic() >= deadline:
            break
        try:
            path = path.resolve()
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            item = _measurement(path, root, estimated=True, deadline=deadline)
            if item is None:
                continue
            item["kind"] = "start"
            result.append(item)
            if follow_imports and depth < 5 and item["bytes"] <= _FILE_BYTES:
                with path.open("rb") as stream:
                    raw = stream.read(_FILE_BYTES)
                # Ignore fenced examples when looking for line-leading imports.
                visible = "\n".join(raw.decode("utf-8", "replace").split("```")[::2])
                pending.extend(
                    (path.parent / Path(match.group(1)).expanduser(), depth + 1)
                    for match in islice(_IMPORT.finditer(visible), 24)
                    if not match.group(1).startswith(("http:", "https:"))
                )
        except (OSError, ValueError, RuntimeError):
            continue
    return result


def _text_response(event: context.Record) -> str | None:
    output = event.get("tool_response", event.get("tool_output", event.get("result")))
    if isinstance(output, dict):
        output = output.get("stdout", output.get("output", output.get("content")))
    return output if isinstance(output, str) else None


def _shell_words(value: object) -> list[str]:
    if isinstance(value, list) and all(isinstance(part, str) for part in value):
        if len(value) >= 3 and value[-2].casefold() in {"-c", "-lc", "-command"}:
            value = value[-1]
        else:
            return [str(part) for part in value]
    if not isinstance(value, str) or re.search(r"[;|&<>\r\n$`]", value):
        return []
    lexer = shlex.shlex(value, posix=True)
    lexer.whitespace_split = True
    lexer.escape = ""
    lexer.commenters = ""
    return list(lexer)


def _shell(
    event: context.Record, inputs: context.Record, cwd: Path, root: Path, deadline: float
) -> list[budget.Measurement]:
    words = _shell_words(inputs.get("command", inputs.get("cmd", inputs.get("CommandLine"))))
    if not words:
        return []
    if words[:2] == ["uv", "run"]:
        words = words[2:]
    if not words:
        return []
    program = Path(words[0]).stem.casefold()
    args = words[1:]
    response = _text_response(event)
    if program == "sk8r" and args and response is not None:
        from sk8r.cli import COMMAND_GROUPS

        name = args[0]
        if not any(name in commands for commands in COMMAND_GROUPS.values()) or args[:2] == ["cost", "clear"]:
            return []
        return [
            {
                "kind": "command",
                "path": f"sk8r {name}",
                "scope": "output",
                "bytes": len(response.encode("utf-8")),
                "estimated": True,
            }
        ]
    start, limit = 1, None
    if program == "head":
        limit = 10
        if len(args) == 3 and args[0] == "-n" and args[1].isascii() and args[1].isdigit():
            limit, args = int(args[1]), args[2:]
    elif program == "sed":
        if len(args) != 3 or args[0] != "-n" or (match := _LINE_RANGE.fullmatch(args[1])) is None:
            return []
        start = int(match[1])
        limit, args = int(match[2] or match[1]) - start + 1, args[2:]
    elif program == "get-content":
        if args and args[0].casefold() in {"-literalpath", "-path"}:
            args = args[1:]
        if len(args) == 3 and args[1].casefold() in {"-totalcount", "-head"} and args[2].isdigit():
            limit, args = int(args[2]), args[:1]
    elif program == "rg":
        numbered = bool(args and args[0] in {"-n", "--line-number"})
        if numbered:
            args = args[1:]
        if args and args[0] == "--":
            args = args[1:]
        elif args and args[0].startswith("-"):
            return []
        if not response or len(args) != 2 or args[-1].startswith("-"):
            return []
        path = (cwd / args[-1]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return []
        if not numbered:
            return [
                {
                    "kind": "read",
                    "path": path.relative_to(root).as_posix(),
                    "scope": "matching lines",
                    "bytes": len(response.encode("utf-8")),
                    "estimated": True,
                }
            ]
        matches = [match for line in response.splitlines() if (match := re.fullmatch(r"(\d+):(.*)", line))]
        if not matches:
            return []
        scope = "lines " + ", ".join(match[1] for match in matches[:20])
        if len(matches) > 20:
            scope += f" (+{len(matches) - 20})"
        size = sum(len(match[2].encode("utf-8")) + 1 for match in matches)
        return [
            {
                "kind": "read",
                "path": path.relative_to(root).as_posix(),
                "scope": scope,
                "bytes": size,
                "estimated": True,
            }
        ]
    elif program not in {"cat", "type"}:
        return []
    if not args or any(name.startswith("-") for name in args):
        return []
    result = []
    for name in args[:24]:
        if not name:
            continue
        path = (cwd / name).resolve()
        if path.is_relative_to(root) and path.is_file():
            item = _measurement(path, root, start=start, limit=limit, estimated=True, deadline=deadline)
            if item is not None:
                result.append(item)
    return result


def observe(tool: str, event: context.Record, deadline: float, *, startup_bytes: int | None = None) -> None:
    """Best-effort measurement for an installed hook. Fail silently."""
    try:
        cwd = _absolute(event.get("cwd"))
        chat = _session(event)
        if cwd is None or chat is None or not re.fullmatch(r"[A-Za-z0-9_.:-]+", chat) or _is_subagent(tool, event):
            return
        cwd = cwd.resolve()
        root = budget.root_for(cwd)
        if root is None or not budget.enabled(root) or monotonic() >= deadline:
            return
        private = budget.private_projects(root)
        if any(cwd.is_relative_to(path) for path, _ in private):
            return
        kind = event.get("hookEventName") if tool == "agy" else event.get("hook_event_name")
        source = event.get("source")
        items: list[budget.Measurement] = []
        if startup_bytes is not None:
            items.append(
                {
                    "kind": "start",
                    "path": "sk8r startup hook",
                    "scope": "output",
                    "bytes": startup_bytes,
                    "estimated": False,
                }
            )
        elif kind == "SessionStart" and (tool == "agy" or source in ("startup", "resume")):
            if (
                tool == "claude"
                and (env_file := _absolute(os.getenv("CLAUDE_ENV_FILE"))) is not None
                and (not env_file.exists() or env_file.is_file())
            ):
                with env_file.open("a", encoding="utf-8", newline="\n") as stream:
                    stream.write(f"\nexport SK8R_COST_CHAT='{chat}'\n")
            if tool == "agy" or source == "startup":
                items = _startup(tool, cwd, root, deadline) or [
                    {"kind": "start", "path": "instruction files", "scope": "none found", "bytes": 0, "estimated": True}
                ]
        elif kind == "PostToolUse":
            if tool == "agy":
                call = context.table(event.get("toolCall"))
                inputs = context.table(call.get("args"))
                name = call.get("name")
            else:
                inputs = context.table(event.get("tool_input"))
                name = event.get("tool_name")
            if name == "Read" and tool == "claude" and isinstance(inputs.get("file_path"), str):
                path = (cwd / inputs["file_path"]).resolve()
                if path.is_relative_to(root) and path.is_file():
                    response = context.table(context.table(event.get("tool_response")).get("file"))
                    offset = response.get("startLine", inputs.get("offset", 1))
                    limit = response.get("numLines", inputs.get("limit"))
                    if type(offset) is int and (limit is None or type(limit) is int):
                        item = _measurement(path, root, start=offset, limit=limit, deadline=deadline)
                        if item is not None:
                            items.append(item)
            elif tool == "agy" and name in ("read_file", "view_file"):
                file_path = inputs.get("Path") or inputs.get("AbsolutePath")
                if isinstance(file_path, str):
                    path = (cwd / file_path).resolve()
                    if path.is_relative_to(root) and path.is_file():
                        start = inputs.get("StartLine", 1)
                        end = inputs.get("EndLine")
                        if type(start) is int and (end is None or (type(end) is int and end >= start)):
                            limit = end - start + 1 if type(end) is int else None
                            item = _measurement(path, root, start=start, limit=limit, deadline=deadline)
                            if item is not None:
                                items.append(item)
            elif isinstance(name, str) and name in _SHELL_TOOLS:
                workdir = _absolute(event.get("tool_cwd")) or _absolute(inputs.get("workdir")) or cwd
                items = _shell(event, inputs, workdir, root, deadline)
        if monotonic() < deadline:
            if private:
                items = [
                    item
                    for item in items
                    if item["scope"] in ("output", "none found")
                    or not any((root / item["path"]).resolve().is_relative_to(path) for path, _ in private)
                ]
            budget.record(root, tool, chat, items)
    except Exception:  # noqa: BLE001 - Telemetry must never affect the host tool.
        return


def command(args: list[str]) -> int:
    """Read one event and return without producing output."""
    deadline = monotonic() + 0.55
    try:
        raw = sys.stdin.buffer.read(_INPUT_BYTES + 1)
        if len(args) == 1 and args[0] in {"claude", "codex", "agy"} and len(raw) <= _INPUT_BYTES:
            observe(args[0], context.table(json.loads(raw.decode("utf-8"))), deadline)
    except (OSError, ValueError, RecursionError):
        pass
    return 0


def main() -> int:
    """Run the standalone usage recorder."""
    return command(sys.argv[1:])
