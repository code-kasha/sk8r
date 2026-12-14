"""Shared helpers for sk8r tests: temporary Git repositories and sample settings."""

from __future__ import annotations

import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SAMPLE_CONFIG = """\
schema_version = 1

[project]
name = "sample"

[run.dev]
description = "Backend, worker and the app"
requires = ["frontend/package.json"]
hint = "This branch has no app. Run: git switch app-branch"

[[run.dev.tabs]]
title = "backend"
dir = "backend"
commands = [
  ["poetry", "run", "python", "manage.py", "migrate"],
  ["poetry", "run", "python", "manage.py", "runserver_plus"],
]

[[run.dev.tabs]]
title = "worker"
dir = "backend"
commands = [["poetry", "run", "python", "manage.py", "run_worker"]]

[[run.dev.tabs]]
title = "app"
dir = "frontend"
commands = [["pnpm", "web"]]

[run.dev.variants.phone]
description = "Served on the network"
replace = { backend = [["poetry", "run", "python", "manage.py", "runserver_plus", "0.0.0.0:8000"]], app = [["pnpm", "app"]] }

[run.web]
[[run.web.tabs]]
title = "server"
commands = [["python", "-m", "http.server"]]
"""


def init_repo(path: Path) -> Path:
    """Create an empty Git repository at ``path`` and return its resolved root."""
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True, capture_output=True)
    for key, value in (("maintenance.auto", "false"), ("gc.auto", "0")):
        subprocess.run(["git", "-C", str(path), "config", key, value], check=True, capture_output=True)
    return path.resolve()


def write_config(root: Path, text: str) -> Path:
    target = root / "sk8r.toml"
    target.write_bytes(text.encode("utf-8"))
    return target


def symlink_or_skip(test: unittest.TestCase, link: Path, target: Path, *, directory: bool = True) -> None:
    """Create a symbolic link, skipping the test where the platform does not allow it."""
    try:
        os.symlink(target, link, target_is_directory=directory)
    except (OSError, NotImplementedError) as exc:  # Windows without Developer Mode
        test.skipTest(f"symbolic links unavailable: {exc}")


def build_sample_tree(root: Path, config) -> None:
    """Create the folders and ``requires`` paths every profile of ``config`` expects."""
    for profile in config.run.values():
        for tab in profile.tabs:
            root.joinpath(*tab.dir.parts).mkdir(parents=True, exist_ok=True)
        for required in profile.requires:
            target = root.joinpath(*required.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                target.write_bytes(b"")


def fake_programs(test: unittest.TestCase, *names: str) -> Path:
    """Put stand-in executables for ``names`` first on PATH for the rest of ``test``.

    Tests must not depend on the developer's own tools (pnpm, poetry, ...): CI machines do not have
    them. Each stand-in exits 0 and does nothing; the folder is removed with the test.
    """
    folder = Path(tempfile.mkdtemp(prefix="sk8r-fake-bin-"))
    test.addCleanup(shutil.rmtree, folder, True)
    for name in names:
        if sys.platform == "win32":
            (folder / f"{name}.cmd").write_bytes(b"@exit /b 0" + bytes([13, 10]))
        else:
            program = folder / name
            program.write_bytes(b"#!/bin/sh" + bytes([10]) + b"exit 0" + bytes([10]))
            program.chmod(program.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    old = os.environ.get("PATH", "")
    os.environ["PATH"] = str(folder) + os.pathsep + old
    test.addCleanup(os.environ.__setitem__, "PATH", old)
    return folder


def run_cli(*argv: str) -> tuple[int, str, str]:
    """Run ``sk8r`` in-process and return its exit code, standard output and standard error."""
    import contextlib
    import io

    from sk8r.cli import main

    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(argv))
        except SystemExit as exc:  # argparse exits for --help and usage errors
            code = exc.code if isinstance(exc.code, int) else 1
    return code, out.getvalue(), err.getvalue()


def source_env() -> dict[str, str]:
    """Let subprocesses import this checkout when their working directory changes."""
    return {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}


def git_hook_env(bin_dir: Path) -> dict[str, str]:
    """Expose a source launcher to Git's POSIX hook shell, including Git for Windows."""
    bin_dir.mkdir()
    launcher = bin_dir / "sk8r"
    python = shlex.quote(Path(sys.executable).as_posix())
    launcher.write_text(f'#!/bin/sh\nexec {python} -m sk8r "$@"\n', encoding="utf-8", newline="\n")
    launcher.chmod(0o755)
    env = source_env()
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    return env


class TempDirTestCase(unittest.TestCase):
    """Gives each test a fresh temporary folder in ``self.tmp``."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="sk8r-test-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()


# Protect real T3 state in every test, including direct API calls.
from sk8r import t3settings as _t3settings

_original_settings_path = _t3settings.settings_path
_original_read_regular = _t3settings.read_regular


def _guard_settings(path=None):
    resolved = _original_settings_path(path)
    if resolved.is_relative_to(Path.home() / ".t3"):
        raise AssertionError("test attempted to resolve real T3 settings; pass a temporary file explicitly")
    return resolved


def _guard_settings_read(path):
    if path.absolute().is_relative_to(Path.home() / ".t3"):
        raise AssertionError("test attempted to read real T3 settings")
    return _original_read_regular(path)


_t3settings.settings_path = _guard_settings
_t3settings.read_regular = _guard_settings_read

_original_settings_backup = _t3settings.backup


def _guard_settings_backup(path, old):
    _guard_settings(path)
    return _original_settings_backup(path, old)


_t3settings.backup = _guard_settings_backup


# Each test process, including an xdist worker, gets its own user settings and Git config.
from sk8r import defaults as _defaults

_user_tmp = tempfile.TemporaryDirectory(prefix="sk8r-test-user-")
_user = Path(_user_tmp.name)
_git_config = _user / "gitconfig"
_git_config.write_text("[user]\nname = sk8r Test\nemail = test@example.invalid\n", encoding="utf-8")
os.environ.update(
    SK8R_DEFAULTS=str(_user / "defaults.toml"),
    SK8R_T3_SETTINGS=str(_user / "t3" / "settings.json"),
    CLAUDE_CONFIG_DIR=str(_user / "claude"),
    CODEX_HOME=str(_user / "codex"),
    LOCALAPPDATA=str(_user / "state"),
    XDG_STATE_HOME=str(_user / "state"),
    GIT_CONFIG_GLOBAL=str(_git_config),
)
_original_defaults_path = _defaults.defaults_path


def _guard_defaults_path(path=None):
    resolved = _original_defaults_path(path)
    homes = [Path.home() / ".config" / "sk8r"]
    if os.environ.get("APPDATA"):
        homes.append(Path(os.environ["APPDATA"]) / "sk8r")
    if any(resolved.is_relative_to(home) for home in homes):
        raise AssertionError("test attempted to resolve real user defaults")
    return resolved


_defaults.defaults_path = _guard_defaults_path


# Repository trust: tests that are not about trust see every project as approved, so they keep
# testing what they test. Trust tests set AUTO_TRUST = False (see TrustTestCase) and use their own
# trust store. The store always lives beside the isolated defaults file above.
from dataclasses import replace as _replace

from sk8r import trust as _trust

AUTO_TRUST = True
_original_trust_status = _trust.status


def _trust_status(config):
    current = _original_trust_status(config)
    if AUTO_TRUST and not current.trusted:
        return _replace(current, state="trusted", added=(), removed=())
    return current


_trust.status = _trust_status


class TrustTestCase(TempDirTestCase):
    """Real trust checks with a trust store of the test's own."""

    def setUp(self) -> None:
        super().setUp()
        global AUTO_TRUST
        AUTO_TRUST = False
        self.addCleanup(globals().__setitem__, "AUTO_TRUST", True)
        old = os.environ.get("SK8R_DEFAULTS")
        os.environ["SK8R_DEFAULTS"] = str(self.tmp / "user" / "defaults.toml")
        self.addCleanup(os.environ.__setitem__, "SK8R_DEFAULTS", old or "")
