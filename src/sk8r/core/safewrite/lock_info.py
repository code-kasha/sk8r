"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: GPT-6.3 Astra
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import ctypes
import json
import os
import socket
import sys
import time
from pathlib import Path
from typing import Any

from sk8r.core.errors import UnsafePathError
from sk8r.core.paths import inspect_link_state
from sk8r.core.safewrite.os_lock import read_lock_bytes

MAX_LOCK_BYTES = 4096
OS_LOCK_MARK = "os"
RELEASED_STAMP = b'{"lock":"os","released":true}'
_MAX_PID = (1 << 31) - 1
_MAX_TIME_NS = (1 << 63) - 1
_WIN_PROCESS_QUERY_LIMITED_INFO = 0x1000
_WIN_STILL_ACTIVE = 259
_RECLAIMABLE_STATES = frozenset({"idle", "stale_pid"})


def current_pid_namespace() -> str | None:
    if not sys.platform.startswith("linux"):
        return None
    try:
        return os.readlink("/proc/self/ns/pid")
    except OSError:
        return None


def _probe_pid_alive(pid: int) -> bool | None:
    if pid <= 0 or pid > _MAX_PID:
        return False
    if os.name == "nt":
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32]
            k32.OpenProcess.restype = ctypes.c_void_p
            k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
            k32.GetExitCodeProcess.restype = ctypes.c_bool
            k32.CloseHandle.argtypes = [ctypes.c_void_p]
            k32.CloseHandle.restype = ctypes.c_bool
            handle = k32.OpenProcess(_WIN_PROCESS_QUERY_LIMITED_INFO, False, int(pid))
            if not handle:
                err = ctypes.get_last_error()
                return True if err == 5 else (False if err == 87 else None)
            try:
                code = ctypes.c_uint32()
                return code.value == _WIN_STILL_ACTIVE if k32.GetExitCodeProcess(handle, ctypes.byref(code)) else None
            finally:
                k32.CloseHandle(handle)
        except (OSError, AttributeError, OverflowError, ctypes.ArgumentError):
            return None
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, OverflowError):
        return None


def _valid_int(val: object, low: int, high: int) -> int | None:
    if isinstance(val, bool) or not isinstance(val, int) or val < low or val > high:
        return None
    return val


def _parse_lock_payload(raw: bytes) -> dict[str, Any] | None:
    try:
        text = raw.decode("utf-8").strip()
    except UnicodeDecodeError:
        return None
    if not text:
        return None
    if text.startswith("{"):
        try:
            obj = json.loads(text)
        except (ValueError, RecursionError):
            return None
        if not isinstance(obj, dict):
            return None
        pid = _valid_int(obj.get("pid"), 1, _MAX_PID)
        raw_time = obj.get("time_ns")
        time_ns = None if raw_time is None else _valid_int(raw_time, 0, _MAX_TIME_NS)
        if pid is None or (raw_time is not None and time_ns is None):
            return None
        return {
            "pid": pid, "time_ns": time_ns, "os_lock": obj.get("lock") == OS_LOCK_MARK,
            "id": obj.get("id") if isinstance(obj.get("id"), str) else None,
            "host": obj.get("host") if isinstance(obj.get("host"), str) else None,
            "os": obj.get("os") if isinstance(obj.get("os"), str) else None,
            "pid_ns": obj.get("pid_ns") if isinstance(obj.get("pid_ns"), str) else None,
        }
    parsed: dict[str, str] = {}
    for token in text.split():
        if "=" not in token:
            return None
        key, value = token.split("=", 1)
        parsed[key] = value
    if "pid" not in parsed:
        return None
    try:
        pid = _valid_int(int(parsed["pid"]), 1, _MAX_PID)
        raw_t = int(parsed["time_ns"]) if "time_ns" in parsed else None
        time_ns = None if raw_t is None else _valid_int(raw_t, 0, _MAX_TIME_NS)
    except ValueError:
        return None
    if pid is None or (raw_t is not None and time_ns is None):
        return None
    return {
        "pid": pid, "time_ns": time_ns, "os_lock": False,
        "id": parsed.get("id"), "host": parsed.get("host"),
        "os": parsed.get("os"), "pid_ns": parsed.get("pid_ns"),
    }


def describe_lock_bytes(path: Path, raw: bytes) -> dict[str, Any]:
    info: dict[str, Any] = {"lock_path": str(path)}
    if raw.strip() == RELEASED_STAMP:
        return {**info, "state": "idle", "guidance": f"Lockfile is released; the next sk8r write clears it. If sk8r 0.4.0 or earlier refuses to write, close every sk8r command for this project, then delete `{path}`."}
    if not raw.strip():
        return {**info, "state": "unstamped", "guidance": f"sk8r 0.4.0 or earlier may be starting; wait for it to finish, then run this again. If this stays, close every sk8r command for this project, then delete `{path}`."}

    parsed = _parse_lock_payload(raw)
    if parsed is None:
        return {
            **info,
            "state": "malformed",
            "guidance": f"sk8r doesn't recognise what is in lockfile `{path}`, so it leaves the file alone. sk8r 0.4.0 or earlier may still hold it; wait for other sk8r commands to finish, then run this again. If this stays, close every sk8r command for this project, then delete `{path}`.",
        }

    info.update(parsed)
    if parsed["time_ns"] is not None:
        info["age_seconds"] = max(0.0, round((time.time_ns() - parsed["time_ns"]) / 1_000_000_000, 3))
    pid, host, lock_os = parsed["pid"], parsed["host"], parsed["os"]
    after_crash = (
        "If it crashed, the next write reclaims the lockfile automatically."
        if parsed["os_lock"]
        else f"It was written by sk8r 0.4.0 or earlier: if that command crashed, close every sk8r command for this project, then delete `{path}`."
    )
    cur_host, cur_os = socket.gethostname(), sys.platform
    if host and host != cur_host:
        return {**info, "state": "foreign_host", "guidance": f"Lock belongs to host `{host}` (pid {pid}); wait for sk8r to finish there, then run this again. {after_crash}"}
    if lock_os and lock_os != cur_os:
        return {**info, "state": "different_os", "guidance": f"Lock belongs to OS `{lock_os}` (pid {pid}); wait for sk8r to finish there, then run this again. {after_crash}"}
    if not host or not lock_os:
        return {**info, "state": "uncertain", "guidance": f"Lockfile `{path}` (pid {pid}) lacks host/OS identity; wait for any other sk8r command to finish, then run this again. {after_crash}"}
    if cur_os.startswith("linux"):
        cur_ns = current_pid_namespace()
        if not parsed["pid_ns"] or not cur_ns:
            return {**info, "state": "uncertain", "guidance": f"Lockfile `{path}` (pid {pid}) can't confirm its PID namespace; wait for any other sk8r command to finish, then run this again. {after_crash}"}
        if parsed["pid_ns"] != cur_ns:
            return {**info, "state": "different_namespace", "guidance": f"Lock belongs to another PID namespace (pid {pid}); wait for sk8r to finish there, then run this again. {after_crash}"}

    alive = _probe_pid_alive(pid)
    info["pid_alive"] = alive
    if alive is True:
        return {**info, "state": "live", "guidance": f"Process {pid} on `{cur_host}` appears active; wait for it to finish, then run this again. {after_crash}"}
    if alive is False:
        return {**info, "state": "stale_pid", "guidance": f"Process {pid} on `{cur_host}` is not running; the next write reclaims `{path}` automatically."}
    return {**info, "state": "uncertain", "guidance": f"Can't confirm whether pid {pid} is running; wait for any other sk8r command to finish, then run this again. {after_crash}"}


def inspect_lock_file(lock_file: Path) -> dict[str, Any]:
    path = lock_file if isinstance(lock_file, Path) else Path(lock_file)
    info: dict[str, Any] = {"lock_path": str(path)}
    try:
        if inspect_link_state(path):
            return {**info, "state": "symlink", "guidance": f"Lockfile `{path}` is a link, which sk8r refuses. Close every sk8r command for this project, then remove the link."}
    except UnsafePathError as exc:
        return {**info, "state": "unreadable", "guidance": str(exc)}
    try:
        raw = read_lock_bytes(path, MAX_LOCK_BYTES)
    except FileNotFoundError:
        return {**info, "state": "absent", "guidance": "No lockfile present."}
    except OSError as exc:
        return {**info, "state": "unreadable", "guidance": f"Can't read lockfile `{path}`: {exc}."}
    return describe_lock_bytes(path, raw)


def held_by_older_version(path: Path, raw: bytes) -> bool:
    diag = describe_lock_bytes(path, raw)
    return not diag.get("os_lock", False) and diag["state"] not in _RECLAIMABLE_STATES
