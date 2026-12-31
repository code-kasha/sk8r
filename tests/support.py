"""
Written by: Gemini 4 Neon
Reviewed by: Claude Opus 5.6
Date: 2026-12-31
Docs: src/sk8r/docs/INDEX.md
"""

from __future__ import annotations

import atexit
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path

from sk8r.core.git.runner import sanitized_git_env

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
        tpl = Path(tempfile.mkdtemp(prefix="sk8r-tpl-")).resolve()
        atexit.register(shutil.rmtree, tpl, True)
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
            git_run(tpl, "commit", "-q", "-m", commit_message, config=extra_config)
        _TEMPLATES[key] = tpl
        template = tpl
    shutil.copytree(template, dest, dirs_exist_ok=True)
    return dest
