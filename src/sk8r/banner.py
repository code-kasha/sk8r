"""The interactive terminal mark for bare sk8r and its version command."""

import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext

from sk8r._mark import ROWS, WIDTH

_CORAL = "\x1b[38;2;255;122;89m"
_DIM = "\x1b[2m"
_RESET = "\x1b[0m"
_AUTOMATION = ("CI", "CLAUDECODE", "CODEX_CI", "CODEX_THREAD_ID", "T3CODE_THREAD_ID", "GIT_INDEX_FILE")


@contextmanager
def _windows_vt() -> Iterator[bool]:
    """Temporarily enable ANSI processing on the stdout console handle."""
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_mode = kernel32.GetConsoleMode
    get_mode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    get_mode.restype = wintypes.BOOL
    set_mode = kernel32.SetConsoleMode
    set_mode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    set_mode.restype = wintypes.BOOL

    mode = wintypes.DWORD()
    try:
        handle = msvcrt.get_osfhandle(sys.stdout.fileno())
    except OSError:
        yield False
        return
    if not get_mode(handle, ctypes.byref(mode)):
        yield False
        return
    # ANSI processing requires both ENABLE_PROCESSED_OUTPUT and ENABLE_VIRTUAL_TERMINAL_PROCESSING.
    desired = mode.value | 0x0001 | 0x0004
    if desired == mode.value:
        yield True
        return
    enabled = bool(set_mode(handle, desired))
    try:
        yield enabled
    finally:
        if enabled:
            set_mode(handle, mode.value)


def _render(version: str, color: bool) -> str:
    labels = (
        (f"sk8r {version}", True),
        ("Keep your momentum", False),
        ("Windows: used daily. Linux: used under WSL.", True),
        ("Linux and macOS: automated tests each release.", True),
    )
    lines = []
    for row, (label, dim) in zip(ROWS, labels, strict=True):
        art = row.ljust(WIDTH)
        if color:
            art = f"{_CORAL}{art}{_RESET}"
            if dim:
                label = f"{_DIM}{label}{_RESET}"
        lines.append(f"{art}   {label}")
    return "\n".join(lines)


def show(version: str) -> bool:
    """Print the banner on a human-operated terminal and report whether it was shown."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()) or any(name in os.environ for name in _AUTOMATION):
        return False
    color = "NO_COLOR" not in os.environ
    with _windows_vt() if color and sys.platform == "win32" else nullcontext(color) as enabled:
        print(_render(version, enabled), flush=True)
    return True
