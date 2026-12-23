"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), Claude Opus 5.6, Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import ctypes
import errno
import json
import os
import socket
import stat
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Self

from sk8r.core.errors import (
    LockBusyError,
    NonRegularFileError,
    Sk8rError,
    SymlinkRefusedError,
    UnsafePathError,
)
from sk8r.core.paths import assert_safe_private_path, ensure_private_dir, inspect_link_state
from sk8r.core.safewrite.os_lock import read_lock_bytes, try_lock_fd, unlock_fd

MAX_LOCK_BYTES = 4096
_MAX_PID = (1 << 31) - 1
_MAX_TIME_NS = (1 << 63) - 1
_WIN_PROCESS_QUERY_LIMITED_INFO = 0x1000
_WIN_STILL_ACTIVE = 259


def _current_pid_namespace() -> str | None:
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
        except ValueError:
            return None
        if not isinstance(obj, dict):
            return None
        pid = _valid_int(obj.get("pid"), 1, _MAX_PID)
        raw_time = obj.get("time_ns")
        time_ns = None if raw_time is None else _valid_int(raw_time, 0, _MAX_TIME_NS)
        if pid is None or (raw_time is not None and time_ns is None):
            return None
        return {
            "pid": pid, "time_ns": time_ns,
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
        "pid": pid, "time_ns": time_ns,
        "id": parsed.get("id"), "host": parsed.get("host"),
        "os": parsed.get("os"), "pid_ns": parsed.get("pid_ns"),
    }


def inspect_lock_file(lock_file: Path) -> dict[str, Any]:
    path = lock_file if isinstance(lock_file, Path) else Path(lock_file)
    info: dict[str, Any] = {"lock_path": str(path)}
    try:
        if inspect_link_state(path):
            return {**info, "state": "symlink", "guidance": f"Lockfile `{path}` is a link; inspect and remove it manually."}
    except UnsafePathError as exc:
        return {**info, "state": "unreadable", "guidance": str(exc)}
    try:
        raw = read_lock_bytes(path, MAX_LOCK_BYTES)
    except FileNotFoundError:
        return {**info, "state": "absent", "guidance": "No lockfile present."}
    except OSError as exc:
        return {**info, "state": "unreadable", "guidance": f"Can't read lockfile `{path}`: {exc}."}

    if not raw.strip():
        return {**info, "state": "idle", "guidance": "Lockfile is idle (released)."}

    parsed = _parse_lock_payload(raw)
    if parsed is None:
        return {
            **info,
            "state": "malformed",
            "guidance": f"Lockfile `{path}` is malformed; if no sk8r command is running, the next write will reclaim it automatically.",
        }

    info.update(parsed)
    if parsed["time_ns"] is not None:
        info["age_seconds"] = max(0.0, round((time.time_ns() - parsed["time_ns"]) / 1_000_000_000, 3))
    cur_host, cur_os = socket.gethostname(), sys.platform
    if parsed["host"] and parsed["host"] != cur_host:
        return {**info, "state": "foreign_host", "guidance": f"Lock belongs to host `{parsed['host']}` (pid {parsed['pid']}); verify it finished there before removing `{path}`."}
    if parsed["os"] and parsed["os"] != cur_os:
        return {**info, "state": "different_os", "guidance": f"Lock belongs to OS `{parsed['os']}` (pid {parsed['pid']}); verify it finished there before removing `{path}`."}
    if not parsed["host"] or not parsed["os"]:
        return {**info, "state": "uncertain", "guidance": f"Lockfile `{path}` (pid {parsed['pid']}) lacks host/OS identity; confirm no sk8r command is running before removing it manually."}
    if cur_os.startswith("linux"):
        cur_ns = _current_pid_namespace()
        if not parsed["pid_ns"] or not cur_ns:
            return {**info, "state": "uncertain", "guidance": f"Lockfile `{path}` (pid {parsed['pid']}) cannot confirm PID namespace; verify no sk8r command is running before removing it manually."}
        if parsed["pid_ns"] != cur_ns:
            return {**info, "state": "different_namespace", "guidance": f"Lock belongs to another PID namespace (pid {parsed['pid']}); verify it finished there before removing `{path}`."}

    alive = _probe_pid_alive(parsed["pid"])
    info["pid_alive"] = alive
    if alive is True:
        return {**info, "state": "live", "guidance": f"Process {parsed['pid']} on `{cur_host}` appears active; wait for it to finish."}
    if alive is False:
        return {**info, "state": "stale_pid", "guidance": f"Process {parsed['pid']} on `{cur_host}` is not running; OS-managed locks release automatically on exit, so the next write will reclaim `{path}`."}
    return {**info, "state": "uncertain", "guidance": f"Can't confirm status of pid {parsed['pid']}; verify no sk8r command is running before removing `{path}` manually."}


class WorkspaceLock:
    def __init__(self, lock_file: Path, *, timeout_seconds: float = 0.0, poll_interval: float = 0.01) -> None:
        self.lock_file = Path(lock_file)
        self.timeout_seconds = timeout_seconds
        self.poll_interval = poll_interval
        self._fd: int | None = None
        self._lock_id: str | None = None

    def _busy_error(self) -> LockBusyError:
        diag = inspect_lock_file(self.lock_file)
        if diag.get("state") == "idle":
            diag = {**diag, "state": "acquiring", "guidance": "Another sk8r command is acquiring the lock; wait for it to finish."}
        guidance = diag.get("guidance", "Run this again when it has finished.")
        return LockBusyError(
            f"sk8r: another sk8r command is working in `{self.lock_file.parent}` ({diag.get('state', 'busy')}); nothing was written. {guidance}",
            message_id="core.09f", details=diag,
        )

    def acquire(self) -> None:
        if self._fd is not None:
            raise Sk8rError(f"sk8r: lock `{self.lock_file}` is already held by this instance.", message_id="core.09g")
        parent = self.lock_file.parent
        state_base = parent.parent if parent.name == "locks" else parent
        try:
            ensure_private_dir(state_base, parent)
        except (OSError, NonRegularFileError) as exc:
            raise Sk8rError(f"sk8r: can't lock `{parent}`: {exc}; nothing was written.", message_id="core.09g") from exc
        assert_safe_private_path(state_base, self.lock_file, check_target=True)

        deadline = time.monotonic() + max(0.0, self.timeout_seconds)
        lock_id = uuid.uuid4().hex
        stamp = {
            "id": lock_id, "pid": os.getpid(), "host": socket.gethostname(),
            "os": sys.platform, "pid_ns": _current_pid_namespace(), "time_ns": time.time_ns(),
        }
        payload = (json.dumps(stamp, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")
        open_flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        while True:
            assert_safe_private_path(state_base, self.lock_file, check_target=True)
            try:
                fd = os.open(self.lock_file, open_flags, 0o600)
            except PermissionError as exc:
                if os.name != "nt":
                    raise Sk8rError(f"sk8r: can't lock `{parent}`: {exc}; nothing was written.", message_id="core.09g") from exc
                if time.monotonic() >= deadline:
                    raise self._busy_error() from None
                time.sleep(self.poll_interval)
                continue
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise SymlinkRefusedError(
                        f"sk8r: `{self.lock_file}` is a symlink, which sk8r refuses.",
                        message_id="core.09d",
                    ) from exc
                raise Sk8rError(f"sk8r: can't lock `{parent}`: {exc}; nothing was written.", message_id="core.09g") from exc
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    os.close(fd)
                    raise NonRegularFileError(
                        f"sk8r: lockfile `{self.lock_file}` isn't a regular file.",
                        message_id="core.09d",
                    )
                acquired = try_lock_fd(fd)
            except OSError as exc:
                os.close(fd)
                raise Sk8rError(f"sk8r: can't lock `{parent}`: {exc}; nothing was written.", message_id="core.09g") from exc
            if not acquired:
                os.close(fd)
                if time.monotonic() >= deadline:
                    raise self._busy_error() from None
                time.sleep(self.poll_interval)
                continue
            try:
                assert_safe_private_path(state_base, self.lock_file, check_target=True)
                os.lseek(fd, 0, os.SEEK_SET)
                os.ftruncate(fd, 0)
                os.write(fd, payload)
                os.fsync(fd)
            except (OSError, UnsafePathError) as exc:
                unlock_fd(fd)
                os.close(fd)
                if isinstance(exc, UnsafePathError):
                    raise
                raise Sk8rError(f"sk8r: can't lock `{parent}`: {exc}; nothing was written.", message_id="core.09g") from exc
            self._fd, self._lock_id = fd, lock_id
            return

    def release(self) -> None:
        if self._fd is None:
            return
        fd = self._fd
        self._fd = self._lock_id = None
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            os.ftruncate(fd, 0)
        except OSError:
            pass
        finally:
            unlock_fd(fd)
            try:
                os.close(fd)
            except OSError:
                pass

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.release()
