"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/git.md
"""

from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from sk8r.core.errors import GitError
from sk8r.core.git.guard import BASE_GIT_OVERRIDES
from sk8r.core.git.models import RepoInfo
from sk8r.core.programs import find_program

_GIT_MISSING = "sk8r: Git isn't installed, or isn't on PATH outside this project. Install Git 2.15 or later."

_nohooks_dir: Path | None = None

_ENV_ALLOWLIST = frozenset(
    {
        "PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "TMP", "TEMP", "XDG_CONFIG_HOME",
        "LANG", "LC_ALL", "LC_CTYPE", "TZ",
        "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "USERPROFILE",
        "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
        "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
        "COMMONPROGRAMFILES", "OS", "NUMBER_OF_PROCESSORS",
    }
)

_SAFE_HOST_CONFIG_KEYS = frozenset(
    {
        "user.name",
        "user.email",
        "core.autocrlf",
        "core.eol",
        "safe.directory",
        "core.longpaths",
    }
)

_SAFE_HOST_CONFIG_REGEX = (
    r"^(user\.name|user\.email|core\.autocrlf|core\.eol|safe\.directory|core\.longpaths)$"
)


def empty_hooks_dir() -> str:
    global _nohooks_dir
    if _nohooks_dir is not None and _nohooks_dir.is_dir():
        try:
            if not any(_nohooks_dir.iterdir()):
                return str(_nohooks_dir)
        except OSError:
            pass
    created = Path(tempfile.mkdtemp(prefix="sk8r-nohooks-"))
    _nohooks_dir = created
    atexit.register(shutil.rmtree, created, True)
    return str(created)


def _base_allowlisted_env() -> dict[str, str]:
    env: dict[str, str] = {}
    is_win = os.name == "nt"
    for key, value in os.environ.items():
        check_key = key.upper() if is_win else key
        if check_key in _ENV_ALLOWLIST:
            env[key] = value
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ALLOW_PROTOCOL"] = ""
    env["GIT_LFS_SKIP_SMUDGE"] = "1"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    env["GIT_ASKPASS"] = ""
    env["SSH_ASKPASS"] = ""
    return env


def sanitized_git_env() -> dict[str, str]:
    env = _base_allowlisted_env()
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    return env


def probe_safe_host_config(*, project: Path, timeout: float = 5.0) -> tuple[tuple[str, str], ...]:
    env = _base_allowlisted_env()
    for passthrough in ("GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL"):
        val = os.environ.get(passthrough)
        if val is not None:
            env[passthrough] = val
    hooks_dir = empty_hooks_dir()
    env["GIT_CEILING_DIRECTORIES"] = str(Path(hooks_dir).parent)
    args = [
        "-c", f"core.hooksPath={hooks_dir}",
        *BASE_GIT_OVERRIDES,
        "config", "--includes", "--null", "--get-regexp", _SAFE_HOST_CONFIG_REGEX,
    ]
    proc = exec_git_raw(
        args,
        project=project,
        cwd=Path(hooks_dir),
        env=env,
        timeout=timeout,
        allow_nonzero=True,
    )
    if proc.returncode != 0:
        return ()
    pairs: list[tuple[str, str]] = []
    for entry in proc.stdout.split(b"\x00"):
        if not entry or b"\n" not in entry:
            continue
        raw_key, raw_val = entry.split(b"\n", 1)
        key = raw_key.decode("utf-8", errors="replace").strip().lower()
        if key not in _SAFE_HOST_CONFIG_KEYS:
            continue
        val = raw_val.decode("utf-8", errors="replace")
        pairs.append((key, val))
    return tuple(pairs)


def host_config_args(
    pairs: tuple[tuple[str, str], ...],
    *,
    skip_keys: frozenset[str] = frozenset(),
) -> tuple[str, ...]:
    args: list[str] = []
    for key, val in pairs:
        if key in skip_keys:
            continue
        args.extend(["-c", f"{key}={val}"])
    return tuple(args)


def exec_git_raw(
    args: list[str],
    *,
    project: Path,
    cwd: Path,
    env: dict[str, str],
    timeout: float,
    allow_nonzero: bool = False,
    stdin: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    program = find_program("git", project=project, suffixes=(".exe",))
    if program is None:
        raise GitError(_GIT_MISSING, message_id="core.10a")
    try:
        proc = subprocess.run(
            [program, *args],
            cwd=cwd,
            env=env,
            input=stdin,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GitError(_GIT_MISSING, message_id="core.10a") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"sk8r: `git` timed out after {timeout}s.", message_id="core.10c") from exc
    except OSError as exc:
        raise GitError(f"sk8r: couldn't run Git: {exc}", message_id="core.10c") from exc
    if not allow_nonzero and proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip() or f"exit {proc.returncode}"
        raise GitError(f"sk8r: `git` failed: {detail}", message_id="core.10b")
    return proc


def config_fingerprint(info: RepoInfo) -> tuple[tuple[int, int] | None, ...] | None:
    paths = (info.common_dir / "config", info.git_dir / "config.worktree")
    sig: list[tuple[int, int] | None] = []
    for cfg_path in paths:
        try:
            st = os.stat(cfg_path)
            raw = cfg_path.read_bytes()
        except OSError:
            sig.append(None)
            continue
        if b"[include" in raw.lower():
            return None
        sig.append((st.st_mtime_ns, st.st_size))
    return tuple(sig)
