"""Bounded HTTP start checks with exclusive process ownership and no journal writes."""

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

from sk8r.config import Config, is_loopback_url
from sk8r.git import run_git
from sk8r.programs import tool
from sk8r.start import LaunchPlan, prepare_plan, select_tab, start_findings


class NoRedirect(HTTPRedirectHandler):
    """Count the first response without following it to another server."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """Leave redirects as HTTP responses."""
        return


def listening(host: str, port: int) -> bool:
    """Test whether any resolved address accepts a connection."""
    try:
        with socket.create_connection((host, port), timeout=0.2):
            return True
    except OSError:
        return False


def stop(process: subprocess.Popen) -> None:
    """Stop all descendants, even after the command runner has exited."""
    if os.name == "nt":
        subprocess.run([tool("taskkill"), "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False)
    else:
        # The group is sk8r's own (started with a new session). macOS reports EPERM rather than ESRCH
        # when that group has already exited but is not yet reaped, so both mean "already gone".
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(process.pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
            if sig == signal.SIGTERM:
                time.sleep(0.2)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def verify_tab(config: Config, profile: str, variant: str | None, ref: str) -> dict[str, Any]:
    """Run checked commands in a separate process tree and always clean up."""
    plan = prepare_plan(config, profile, variant)
    tab = select_tab(plan, ref)
    spec = next(t for t in config.run[profile].tabs if t.title == tab.title)
    url = spec.check_url or spec.preview_url
    result: dict[str, Any] = {
        "profile": profile,
        "variant": variant,
        "tab": tab.title,
        "url": url,
        "launched": False,
        "status": None,
        "reason": "",
        "log_path": None,
        "port_free": True,
    }
    if not url:
        result["reason"] = "cannot verify: no check_url or preview_url"
        return result
    if not is_loopback_url(url):
        field = "check_url" if spec.check_url else "preview_url"
        result["reason"] = f"cannot verify: {field} is not on this machine; set check_url to a loopback URL"
        return result
    blocked = [f.message for f in start_findings(config, LaunchPlan(profile, variant, (tab,))) if f.level == "block"]
    if blocked:
        result["reason"] = "blocked: " + "; ".join(blocked)
        return result
    parsed = urlsplit(url)
    host, port = parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)
    if not host or parsed.scheme not in ("http", "https"):
        result["reason"] = "invalid check URL"
        return result
    if listening(host, port):
        result.update(reason="port in use; sk8r never stops or reuses a running server", port_free=False)
        return result
    root = config.source.parent
    folder = root / run_git(["rev-parse", "--git-path", "sk8r/verify"], root).strip()
    folder.mkdir(parents=True, exist_ok=True)
    # The supervisor stays alive until cleanup, keeping Windows taskkill's tree root
    # present even when a command fails or leaves descendants behind.
    runner = """import json, subprocess, sys, time
commands = json.loads(sys.argv[1])
for command in commands:
    code = subprocess.call(command)
    if code:
        break
else:
    code = 0
print('sk8r command runner exited: ' + str(code), flush=True)
while True:
    time.sleep(60)
"""
    from sk8r.doctor import resolve_program

    commands = []
    for command in tab.commands:
        program = resolve_program(root, tab.folder, command[0])
        if program is None:
            raise ValueError(f"program unavailable: {command[0]}")
        if program.suffix.lower() in (".cmd", ".bat") and any('"' in arg or "%" in arg for arg in command[1:]):
            raise ValueError("unsafe batch program arguments")
        commands.append([str(program), *command[1:]])
    with tempfile.NamedTemporaryFile(prefix="check-", suffix=".log", dir=folder, delete=False) as log:
        result["log_path"] = str(Path(log.name))
        process = subprocess.Popen(
            [sys.executable, "-u", "-c", runner, json.dumps(commands)],
            cwd=tab.folder,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=os.name != "nt",
        )
        try:
            deadline = time.monotonic() + spec.check_timeout
            opener = build_opener(ProxyHandler({}), NoRedirect())
            while time.monotonic() < deadline:
                try:
                    with opener.open(url, timeout=min(0.3, max(0.01, deadline - time.monotonic()))) as response:
                        result["status"] = response.status
                except HTTPError as exc:
                    result["status"] = exc.code
                    exc.close()
                except (URLError, OSError, ValueError, HTTPException):
                    pass
                if result["status"] is not None:
                    result.update(launched=True, reason=f"HTTP {result['status']}")
                    break
                if process.poll() is not None or b"sk8r command runner exited:" in Path(log.name).read_bytes():
                    result["reason"] = "command exited before an HTTP answer"
                    break
                time.sleep(0.05)
            else:
                result["reason"] = "timeout waiting for HTTP answer"
        finally:
            stop(process)
    deadline = time.monotonic() + 3
    while listening(host, port) and time.monotonic() < deadline:
        time.sleep(0.05)
    result["port_free"] = not listening(host, port)
    if not result["port_free"]:
        result["reason"] += "; port still in use after cleanup"
    return result


def display(result: dict[str, Any], *, json_mode: bool = False) -> None:
    """Keep application log contents out of JSON."""
    if json_mode:
        print(json.dumps(result))
        return
    print(
        f"{result['profile']}/{result['tab']}: {'launched' if result['launched'] else 'not launched'}: {result['reason']}"
    )
    if not result["launched"] and result["log_path"]:
        print(
            "\n".join(Path(result["log_path"]).read_text(encoding="utf-8", errors="replace").splitlines()[-20:]),
            file=sys.stderr,
        )
