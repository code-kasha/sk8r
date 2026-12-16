"""Fail-open startup and prompt hooks for Claude Code, Codex and Antigravity."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
import tomllib
from pathlib import Path, PurePosixPath
from time import monotonic, time

from sk8r import context, context_cache
from sk8r.config import CONFIG_FILE, CONTEXT_TOOLS, ConfigError, parse_config, parse_context_settings
from sk8r.paths import resolve_inside

WARNING = 'This chat is getting long. Say "wrap up", then start a new chat.'
WRAP_UP = (
    "Follow the project's wrap-up rules. If none exist, save the state, decisions and next step in the plan and log. "
    "Give the user the next chat's first message."
)
HOOK_COMMAND = "sk8r-context-hook"
HOOK_TIMEOUT_SECONDS = 1  # The host enforces this, including startup and blocking I/O.
_WORK_SECONDS = 0.7  # Leave the host time for startup, output and teardown.
_INPUT_BYTES = 1024 * 1024
_SETTINGS_BYTES = 256 * 1024
_STARTUP_CHARS = 1600
_PATH_CHARS = 400
_DEFAULT_WARN_TOKENS = 200_000


def _absolute(value: object) -> Path | None:
    if isinstance(value, str) and value and "\0" not in value:
        path = Path(value)
        return path if path.is_absolute() else None
    return None


def _settings(path: Path, *, toml: bool) -> context.Record:
    try:
        mode = path.stat().st_mode
    except FileNotFoundError:
        return {}
    if not stat.S_ISREG(mode):
        raise ValueError("settings must be a regular file")
    with path.open("rb") as stream:
        data = stream.read(_SETTINGS_BYTES + 1)
    if len(data) > _SETTINGS_BYTES:
        raise ValueError("settings exceed the hook's read budget")
    raw = data.decode("utf-8" if toml else "utf-8-sig")
    return context.table(tomllib.loads(raw) if toml else json.loads(raw))


def _project(cwd: Path, deadline: float) -> Path:
    # Avoid launching git in a hook. A .git file also marks the root of a worktree.
    for directory in (cwd, *cwd.parents):
        if monotonic() >= deadline:
            break
        if (directory / ".git").exists() or (directory / CONFIG_FILE).is_file():
            return directory
    return cwd


def _claude_window(value: object) -> int | None:
    if tokens := context.positive_int(value):
        return max(100_000, tokens)
    match = re.fullmatch(r"([0-9]{1,12})([kKmM]?)", value.strip()) if isinstance(value, str) else None
    if not match:
        return None
    digits, suffix = match.groups()
    return max(100_000, int(digits) * {"": 1, "k": 1_000, "m": 1_000_000}[suffix.lower()])


def _claude_point(root: Path, model: str) -> int | None:
    window = _claude_window(os.environ.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW"))
    if window is None:
        user = context_cache.home("CLAUDE_CONFIG_DIR", Path.home() / ".claude")
        for path in (root / ".claude/settings.local.json", root / ".claude/settings.json", user / "settings.json"):
            data = _settings(path, toml=False)
            specific = context.table(context.table(data.get("modelSettings")).get(model))
            configured = specific.get("autoCompactWindow", data.get("autoCompactWindow"))
            if configured == "auto":
                break
            window = _claude_window(configured)
            if window is not None:
                break
    pct = os.environ.get("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE", "")
    if window is not None and re.fullmatch(r"[0-9]{1,3}", pct) and 1 <= int(pct) <= 100:
        return window * int(pct) // 100
    return window


def _codex_point(root: Path, usage: context.Usage) -> int | None:
    home = context_cache.home("CODEX_HOME", Path.home() / ".codex")
    settings = _settings(home / "config.toml", toml=True)
    settings.update(_settings(root / ".codex/config.toml", toml=True))
    configured = context.positive_int(settings.get("model_auto_compact_token_limit"))
    raw_window = context.positive_int(settings.get("model_context_window"))
    window_point = None
    if usage.version == context.CODEX_RULE_VERSION:
        if usage.window is not None:
            window_point = context.positive_int(context.codex_meter_point(usage.window))
        elif raw_window is not None:
            window_point = context.positive_int(raw_window * 90 // 100)
    if configured is not None and window_point is not None:
        return min(configured, window_point)
    return configured or window_point


def _marker(tool: str, session: str) -> Path:
    key = hashlib.sha256(f"{tool}\0{session}".encode()).hexdigest()
    return context_cache.state_directory() / "context-warnings" / key


def _event_name(event: context.Record) -> str | None:
    return context.string(event.get("hook_event_name")) or context.string(event.get("hookEventName"))


def _is_subagent(tool: str | None, event: context.Record) -> bool:
    if event.get("agent_id"):
        return True
    if tool == "agy":
        root_id = context.string(event.get("rootConversationId"))
        conv_id = context.string(event.get("conversationId"))
        if root_id and conv_id and root_id != conv_id:
            return True
    return False


def _session(event: context.Record) -> str | None:
    session = context.string(event.get("session_id")) or context.string(event.get("conversationId"))
    return session if session and len(session) <= 256 and "\0" not in session else None


def _emit(data: context.Record) -> None:
    # A failed write must not surface again during Python's stdout flush.
    os.write(sys.stdout.fileno(), (json.dumps(data) + "\n").encode())


def _pulse_line(root: Path, deadline: float) -> tuple[str, bool]:
    try:
        from sk8r.pulse import status_line
        from sk8r.pulse_startup import read_pulse

        if monotonic() < deadline and (found := read_pulse(root, deadline)) is not None and monotonic() < deadline:
            return status_line(found.facts()), found.state == "flatlined"
    except Exception:  # noqa: BLE001 - Other hook context is still available if the Pulse fails.
        return "", False
    return "", False


def _startup(event: context.Record, deadline: float, *, tool: str | None = None) -> None:
    if (tool != "agy" and event.get("source") != "startup") or _is_subagent(tool, event) or monotonic() >= deadline:
        return
    cwd = _absolute(event.get("cwd"))
    if cwd is None:
        return
    root = _project(cwd, deadline)
    handoff = ""
    try:
        from sk8r.handoff import handoff_lines, read_handoff

        if (
            monotonic() < deadline
            and (facts := read_handoff(root)) is not None
            and monotonic() < deadline
            and (facts["left"] or not facts["total"])
        ):
            handoff = "\n".join(handoff_lines(facts))
    except Exception:  # noqa: BLE001 - A failed handoff must leave the Pulse available.
        handoff = ""
    pulse, flatlined = _pulse_line(root, deadline)
    if not (pulse or handoff):
        return
    available = _STARTUP_CHARS - len(handoff) - bool(handoff)
    line = "\n".join(filter(None, (pulse[:available], handoff)))
    if tool == "agy":
        if flatlined:
            line += "\nThe Pulse has flatlined. Update it before starting new work."
        output: context.Record = {"injectSteps": [{"systemMessage": {"systemMessage": line}}]}
        startup_bytes = len(line.encode("utf-8"))
    else:
        output = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": line}}
        if flatlined:
            output["systemMessage"] = "The Pulse has flatlined. Update it before starting new work."
        notice = context.string(output.get("systemMessage")) or ""
        startup_bytes = len(line.encode("utf-8")) + len(notice.encode("utf-8"))
    _emit(output)
    if tool is not None and monotonic() < deadline:
        from sk8r.budget_hook import observe

        observe(tool, event, deadline, startup_bytes=startup_bytes)


def _path_text(value: object) -> str | None:
    if isinstance(value, str) and 0 < len(value) <= _PATH_CHARS and value.isprintable():
        return value
    return None


def _compact(tool: str, event: context.Record, deadline: float) -> None:
    if event.get("agent_id") or monotonic() >= deadline or (cwd := _absolute(event.get("cwd"))) is None:
        return
    if session := _session(event):
        try:
            _marker(tool, session).unlink(missing_ok=True)
        except OSError:
            pass
    root = _project(cwd, deadline)
    plan, log = "the plan", "the last log entries"
    try:
        project_file = resolve_inside(root, PurePosixPath(CONFIG_FILE))
        if monotonic() < deadline and (data := _settings(project_file, toml=True)):
            project = parse_config(data, source=project_file).project
            # Only the index: re-reading every plan file would fill the chat again.
            if _path_text(str(project.plan)):
                plan = f"the plan ({project.plan})"
            if project.log is not None and _path_text(str(project.log)):
                log = f"the last entries in {project.log}"
    except (ConfigError, OSError, ValueError, RecursionError):
        pass

    line = f"This chat was just compacted. Before going on, re-read the Pulse, {plan}, and {log}."
    if (path_text := _path_text(event.get("transcript_path"))) and monotonic() < deadline:
        try:
            if (transcript := _absolute(path_text)) is not None and transcript.is_file():
                line += f"\nFull transcript: {path_text}"
        except OSError:
            pass
    pulse, _ = _pulse_line(root, deadline)
    if pulse:
        line += f"\n{pulse}"
    _emit({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": line[:_STARTUP_CHARS]}})


def _warn(tool: str, event: context.Record, deadline: float) -> None:
    if event.get("hook_event_name") != "UserPromptSubmit" or event.get("agent_id") or monotonic() >= deadline:
        return
    transcript = _absolute(event.get("transcript_path"))
    cwd = _absolute(event.get("cwd"))
    session = _session(event)
    if transcript is None or cwd is None or session is None:
        return
    marker = _marker(tool, session)
    if marker.exists():
        return
    records = context.read_transcript(tool, transcript, deadline)
    usage = records.current
    model = context.string(event.get("model"))
    if usage is None or (model and model != usage.model) or monotonic() >= deadline:
        return
    root = _project(cwd, deadline)
    limits, threshold = {}, None
    try:
        project_file = resolve_inside(root, PurePosixPath(CONFIG_FILE))
        if data := _settings(project_file, toml=True):
            limits, threshold = parse_context_settings(data, project_file)
    except (ConfigError, OSError, ValueError, RecursionError):
        pass
    if threshold is None and monotonic() < deadline:
        tool_point = _claude_point(root, usage.model) if tool == "claude" else _codex_point(root, usage)
        configured = limits.get(tool, {}).get(usage.model)
        learned = None
        if tool_point is None and configured is None and monotonic() < deadline:
            learned = context_cache.learned_point(tool, usage, transcript, time())
        point = context.resolve_point(tool, usage.model, tool_point, configured, learned)
        if point is not None:
            threshold = min(_DEFAULT_WARN_TOKENS, (point * 3 + 3) // 4)
    if threshold is None or usage.tokens < threshold or monotonic() >= deadline:
        return
    marker.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if monotonic() >= deadline:
        return
    # Exclusive creation is the only point at which an invocation wins the warning.
    with marker.open("xb"):
        pass
    _emit(
        {
            "systemMessage": WARNING,
            "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": WRAP_UP},
        }
    )


def command(args: list[str]) -> int:
    """Read one event and emit the matching startup context or prompt notice."""
    deadline = monotonic() + _WORK_SECONDS
    if len(args) != 1 or args[0] not in CONTEXT_TOOLS:
        return 0
    try:
        raw = sys.stdin.buffer.read(_INPUT_BYTES + 1)
        if len(raw) <= _INPUT_BYTES:
            event = context.table(json.loads(raw.decode("utf-8")))
            if _event_name(event) == "SessionStart":
                if args[0] != "agy" and event.get("source") == "compact":
                    _compact(args[0], event, deadline)
                else:
                    _startup(event, deadline, tool=args[0])
            elif args[0] != "agy":
                _warn(args[0], event, deadline)
    except Exception:  # noqa: BLE001 - The hook must fail open without exposing exception or chat text.
        return 0
    return 0


def main() -> int:
    """Run the context hook without importing the CLI."""
    return command(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
