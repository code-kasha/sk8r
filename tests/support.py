"""
Written by: Gemini 4 Neon
Reviewed by: Claude Opus 5.6, GPT-6.3 Astra, Gemini 4 Neon
Date: 2026-12-31
Docs: src/sk8r/docs/INDEX.md

Shared helpers for prepared Git test repositories, directory links, and
in-process parsing CPU budgets (assert_cpu_budget measures only parsing work in
this process, not full hook startup or runtime).
"""

from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

from sk8r.core.git.runner import sanitized_git_env
from sk8r.trucks.codex.config import HOOK_TIMEOUT_SECONDS

GUARD_CPU_LIMIT_SECONDS = HOOK_TIMEOUT_SECONDS / 5

_DEFAULT_IDENTITY = (
    ("user.name", "Test User"),
    ("user.email", "test@example.com"),
    ("commit.gpgsign", "false"),
)
_TemplateKey = tuple[
    tuple[tuple[str, bytes], ...],
    tuple[str, ...],
    str | None,
    bool,
    str,
    tuple[tuple[str, str], ...],
    bool,
]
_TEMPLATES: dict[_TemplateKey, Path] = {}
_TEMPLATE_DIRS: list[tempfile.TemporaryDirectory[str]] = []


def git_run(
    cwd: Path,
    *args: str,
    config: tuple[tuple[str, str], ...] = (),
) -> subprocess.CompletedProcess[str]:
    options: list[str] = []
    for key, value in (*_DEFAULT_IDENTITY, *config):
        options.extend(("-c", f"{key}={value}"))
    return subprocess.run(
        ["git", *options, *args],
        cwd=cwd,
        env=sanitized_git_env(),
        capture_output=True,
        text=True,
        check=True,
    )


def copy_repo(
    dest: Path,
    *,
    files: Mapping[str, str | bytes] | None = None,
    dirs: tuple[str, ...] = (),
    branch: str | None = None,
    commit: bool = True,
    commit_message: str = "policy",
    extra_config: tuple[tuple[str, str], ...] = (),
    configure_user: bool = False,
) -> Path:
    encoded = tuple(
        sorted(
            (name, content.encode("utf-8") if isinstance(content, str) else content)
            for name, content in (files or {}).items()
        )
    )
    key: _TemplateKey = (
        encoded,
        tuple(dirs),
        branch,
        commit,
        commit_message,
        tuple(extra_config),
        configure_user,
    )
    template = _TEMPLATES.get(key)
    if template is None:
        temp_dir = tempfile.TemporaryDirectory(prefix="sk8r-tpl-")
        _TEMPLATE_DIRS.append(temp_dir)
        atexit.register(temp_dir.cleanup)
        tpl = Path(temp_dir.name).resolve()
        init_args = ("init", "-q", "-b", branch) if branch else ("init", "-q")
        git_run(tpl, *init_args, config=extra_config)
        if configure_user:
            cfg = tpl / ".git" / "config"
            cfg.write_text(
                cfg.read_text(encoding="utf-8") + "\n[user]\n\tname = Test User\n\temail = test@example.com\n",
                encoding="utf-8",
            )
        for folder in dirs:
            (tpl / folder).mkdir(parents=True, exist_ok=True)
        for name, data in encoded:
            target = tpl / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if commit and encoded:
            git_run(tpl, "add", "-A", config=extra_config)
            config = (*extra_config, ("maintenance.auto", "false"))
            git_run(tpl, "commit", "-q", "-m", commit_message, config=config)
        _TEMPLATES[key] = tpl
        template = tpl
    shutil.copytree(template, dest, dirs_exist_ok=True)
    return dest


def make_dir_link(link: Path, target: Path) -> None:
    if os.name == "nt":
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
    else:
        os.symlink(target, link)


@contextmanager
def assert_cpu_budget(
    case: unittest.TestCase,
    *,
    limit: float = GUARD_CPU_LIMIT_SECONDS,
) -> Iterator[None]:
    started = time.process_time()
    yield
    elapsed = time.process_time() - started
    case.assertLess(
        elapsed,
        limit,
        f"Took {elapsed:.2f}s CPU time (limit {limit:.1f}s, derived from HOOK_TIMEOUT_SECONDS={HOOK_TIMEOUT_SECONDS}s)",
    )
