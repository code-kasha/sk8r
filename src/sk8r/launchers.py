"""Terminal adapters: pure scripts and argument lists, one subprocess boundary."""

import base64
import hashlib
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from sk8r.programs import tool, which
from sk8r.start import LaunchPlan, PlannedTab


class LauncherError(ValueError):
    """The requested terminal launcher is unavailable or failed to start."""


def invoke(argv: list[str]) -> subprocess.CompletedProcess[str]:
    """Run one launcher command and capture its output; the only place a process starts.

    The exit code is returned, not raised: callers read it to tell a missing
    tmux session from a failure.
    """
    return subprocess.run(
        [tool(argv[0]), *argv[1:]], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
    )


def ps_quote(value: str) -> str:
    """Quote ``value`` as a PowerShell single-quoted string."""
    return "'" + value.replace("'", "''") + "'"


def powershell_script(tab: PlannedTab) -> str:
    """Build the PowerShell script for one tab: its commands in order, stopping at the first failure."""
    lines = ["$ErrorActionPreference = 'Stop'", "Set-Location -LiteralPath " + ps_quote(str(tab.folder)), "try {"]
    for command in tab.commands:
        lines += [
            "$global:LASTEXITCODE = 0",
            "& " + " ".join(map(ps_quote, command)),
            "if (-not $? -or $LASTEXITCODE -ne 0) { throw 'Command failed; remaining commands skipped.' }",
        ]
    return "\n".join([*lines, "} catch { Write-Host $_ -ForegroundColor Red }"])


def wt_arguments(plan: LaunchPlan) -> list[str]:
    """Build the Windows Terminal command line: one new window with a tab per planned tab.

    Each tab's script is passed base64-encoded, so no quoting survives or breaks on the way.
    """
    args = ["wt", "-w", "new"]
    for i, tab in enumerate(plan.tabs):
        if i:
            args.append(";")
        encoded = base64.b64encode(powershell_script(tab).encode("utf-16le")).decode("ascii")
        args += [
            "new-tab",
            "--title",
            tab.title.replace(";", "\\;"),
            "pwsh",
            "-NoLogo",
            "-NoExit",
            "-EncodedCommand",
            encoded,
        ]
    return args


def shell_script(tab: PlannedTab) -> str:
    """Build the POSIX shell line for one tab: its commands chained, then an interactive shell."""
    commands = []
    for program, *args in tab.commands:
        # Keep the fallback interpreter when a tmux server inherited a different PATH.
        if sys.platform == "linux" and program == "python3" and not which("python") and (found := which(program)):
            program = str(Path(found).resolve())
        commands.append(shlex.join([program, *args]))
    return " && ".join(commands) + '; exec "${SHELL:-sh}"'


def session_name(project: str, plan: LaunchPlan) -> str:
    """Name the tmux session for a plan: readable, safe for tmux and unique per project, profile and variant."""
    raw = "-".join(filter(None, (project, plan.profile, plan.variant)))
    safe = re.sub(r"[^A-Za-z0-9_-]", "-", raw).strip("-")[:60] or "sk8r"
    return "sk8r-" + safe + "-" + hashlib.sha256(raw.encode()).hexdigest()[:8]


def tmux_arguments(plan: LaunchPlan, name: str) -> list[str]:
    """Build the tmux command line: a detached session named ``name`` with a window per planned tab."""
    args = ["tmux", "new-session", "-d", "-s", name]
    for i, tab in enumerate(plan.tabs):
        if i:
            args += [";", "new-window", "-t", name + ":"]
        args += [
            value[:-1] + "\\;" if value.endswith(";") else value
            for value in ["-n", tab.title, "-c", str(tab.folder), shlex.join(["sh", "-c", shell_script(tab)])]
        ]
    return args


def applescript_quote(value: str) -> str:
    """Quote ``value`` as an AppleScript string literal."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r") + '"'


def terminal_arguments(plan: LaunchPlan) -> list[str]:
    """Build the ``osascript`` command line that opens a titled Terminal.app window per planned tab."""
    lines = ['tell application "Terminal"', "activate"]
    for tab in plan.tabs:
        script = "cd " + shlex.quote(str(tab.folder)) + " && " + shell_script(tab)
        lines += [
            "set launchedWindow to do script " + applescript_quote(script),
            "set custom title of launchedWindow to " + applescript_quote(tab.title),
        ]
    return ["osascript", "-e", "\n".join([*lines, "end tell"])]


def select_launcher(requested: str, platform: str, which: Callable[[str], str | None]) -> str:
    """Choose a launcher: the requested one if its tools exist, otherwise the first available.

    Args:
        requested: ``auto``, ``wt``, ``tmux``, ``terminal`` or ``print``.
        platform: The ``sys.platform`` value to decide for.
        which: Looks a tool up on ``PATH`` (``sk8r.programs.which``, never the current folder); injected for tests.

    Returns:
        The launcher's name; ``print`` when ``auto`` finds no terminal.

    Raises:
        LauncherError: A specific launcher was requested and its tools are missing.
    """
    available = {
        "wt": platform == "win32" and bool(which("wt") and which("pwsh")),
        "tmux": platform != "win32" and bool(which("tmux")),
        "terminal": platform == "darwin" and bool(which("osascript")),
        "print": True,
    }
    if requested != "auto":
        if not available[requested]:
            tools = {"wt": "wt and pwsh", "tmux": "tmux", "terminal": "osascript"}
            raise LauncherError(f"launcher {requested!r} unavailable on {platform}; requires {tools[requested]}")
        return requested
    return next((name for name in ("wt", "tmux", "terminal") if available[name]), "print")


def launch(plan: LaunchPlan, project: str, requested: str = "auto") -> str:
    """Start the plan's tabs in a terminal and return a one-line report for the user.

    Raises:
        LauncherError: The launcher is unavailable, failed, or its tmux session already exists.
    """
    action = "switch-client" if os.environ.get("TMUX") else "attach-session"
    selected = select_launcher(requested, sys.platform, which)
    if selected == "print":
        return "No terminal started (print fallback). Run the commands above manually."
    name = session_name(project, plan)  # used by tmux only
    if selected == "wt":
        args = wt_arguments(plan)
    elif selected == "terminal":
        args = terminal_arguments(plan)
    else:
        probe = invoke(["tmux", "has-session", "-t", "=" + name])
        if probe.returncode == 0:
            raise LauncherError(f"tmux session {name!r} already exists; attach with: tmux {action} -t {name}")
        args = tmux_arguments(plan, name)
    try:
        result = invoke(args)
    except FileNotFoundError as exc:
        if requested != "auto":
            raise LauncherError(f"launcher {selected!r} disappeared; missing tool: {exc.filename or selected}") from exc
        return "Launcher disappeared; run the commands above manually."
    if result.returncode:
        raise LauncherError(f"{selected} failed: {result.stderr.strip() or result.stdout.strip()}")
    if selected == "tmux":
        return f"Started detached tmux session {name}. Attach: tmux {action} -t {name}"
    return f"Started {selected} with {len(plan.tabs)} tabs/windows."
