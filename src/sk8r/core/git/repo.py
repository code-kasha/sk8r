"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-31
Docs: src/sk8r/docs/code/core/git.md
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from sk8r.core.errors import GitError, GitOperationForbiddenError, NotAGitRepositoryError
from sk8r.core.git.commit import commit_changes
from sk8r.core.git.guard import (
    BASE_GIT_OVERRIDES,
    check_command_allowed,
    extract_local_safe_keys,
    parse_dynamic_overrides,
)
from sk8r.core.git.inspect import (
    ahead_behind,
    current_branch,
    has_commits,
    head_commit,
    history_paths,
    local_branches,
    ls_files,
    read_blob,
    recent_commits,
    repo_status,
)
from sk8r.core.git.models import CommitInfo, RepoInfo, RepoStatus
from sk8r.core.git.runner import (
    config_fingerprint,
    empty_hooks_dir,
    exec_git_raw,
    host_config_args,
    probe_safe_host_config,
    sanitized_git_env,
)

_REPO_CONFIG_PROBE_REGEX = (
    r"^(filter\.|diff\.|merge\.|gpg\.|user\.name$|user\.email$|core\.autocrlf$|core\.eol$|core\.longpaths$)"
)


class CoreGit:
    def __init__(self, repo_info: RepoInfo, *, timeout_seconds: float = 15.0) -> None:
        self.info = repo_info
        self.timeout_seconds = timeout_seconds
        self._cached_sig: tuple[tuple[int, int] | None, ...] | None = None
        self._cached_dynamic: tuple[str, ...] | None = None
        self._cached_local_safe: frozenset[str] = frozenset()
        self._cached_host_env: tuple[str | None, str | None, str | None] | None = None
        self._cached_host_pairs: tuple[tuple[str, str], ...] = ()

    @classmethod
    def discover(cls, start_path: Path, *, timeout_seconds: float = 15.0) -> CoreGit:
        folder = Path(start_path)
        if not folder.exists():
            raise NotAGitRepositoryError(f"sk8r: `{folder}` doesn't exist.", message_id="core.10d")
        if not folder.is_dir():
            raise NotAGitRepositoryError(f"sk8r: `{folder}` isn't a folder.", message_id="core.10d")

        env = sanitized_git_env()
        env["LC_ALL"] = "C"
        safe_host = host_config_args(probe_safe_host_config(project=folder, timeout=min(timeout_seconds, 5.0)))
        base = ["--literal-pathspecs", "-c", f"core.hooksPath={empty_hooks_dir()}", *BASE_GIT_OVERRIDES, *safe_host]
        probe_cmd = [*base, "rev-parse", "--is-bare-repository", "--show-toplevel", "--git-dir", "--git-common-dir"]
        probe = exec_git_raw(
            probe_cmd, project=folder, cwd=folder, env=env, timeout=timeout_seconds, allow_nonzero=True
        )
        if probe.returncode != 0:
            if b"detected dubious ownership" in probe.stderr:
                raise GitError(
                    f"sk8r: Git refused to open `{folder}` because of its owner. "
                    "Check who owns the repository. Only you can decide whether to trust it with `safe.directory`.",
                    message_id="core.10g",
                )
            bare = exec_git_raw(
                [*base, "rev-parse", "--is-bare-repository"],
                project=folder,
                cwd=folder,
                env=env,
                timeout=timeout_seconds,
                allow_nonzero=True,
            )
            if bare.returncode == 0 and bare.stdout.decode("utf-8", errors="replace").strip() == "true":
                raise NotAGitRepositoryError(
                    f"sk8r: `{folder}` has no working files; it may be a bare repository.",
                    message_id="core.10e",
                )
            raise NotAGitRepositoryError(
                f"sk8r: `{folder}` isn't inside a Git repository. Open the project's folder, or run `git init` there to start one.",
                message_id="core.07",
            )
        lines = probe.stdout.decode("utf-8", errors="strict").splitlines()
        if len(lines) < 4:
            raise GitError("sk8r: couldn't read Git repository paths.", message_id="core.10b")
        if lines[0].strip() == "true":
            raise NotAGitRepositoryError(
                f"sk8r: `{folder}` has no working files; it may be a bare repository.",
                message_id="core.10e",
            )
        root = Path(lines[1]).resolve(strict=False)
        raw_git, raw_common = Path(lines[2]), Path(lines[3])
        git_dir = raw_git.resolve(strict=False) if raw_git.is_absolute() else (folder / raw_git).resolve(strict=False)
        common_dir = (
            raw_common.resolve(strict=False)
            if raw_common.is_absolute()
            else (folder / raw_common).resolve(strict=False)
        )
        info = RepoInfo(root=root, git_dir=git_dir, common_dir=common_dir, is_worktree=(git_dir != common_dir))
        return cls(info, timeout_seconds=timeout_seconds)

    def _exec(
        self, args: list[str], *, env: dict[str, str], allow_nonzero: bool = False
    ) -> subprocess.CompletedProcess[bytes]:
        return exec_git_raw(
            args,
            project=self.info.root,
            cwd=self.info.root,
            env=env,
            timeout=self.timeout_seconds,
            allow_nonzero=allow_nonzero,
        )

    def _repo_config_state(self, env: dict[str, str]) -> tuple[tuple[str, ...], frozenset[str]]:
        sig = config_fingerprint(self.info)
        if sig is not None and sig == self._cached_sig and self._cached_dynamic is not None:
            return self._cached_dynamic, self._cached_local_safe
        cfg_cmd = [
            "--git-dir", str(self.info.git_dir),
            "config", "--includes", "--name-only", "--get-regexp",
            _REPO_CONFIG_PROBE_REGEX,
        ]
        cfg = self._exec(cfg_cmd, env=env, allow_nonzero=True)
        raw = cfg.stdout.decode("utf-8", errors="replace") if cfg.returncode == 0 else ""
        dynamic = parse_dynamic_overrides(raw)
        local_safe = extract_local_safe_keys(raw)
        if sig is not None:
            self._cached_sig = sig
            self._cached_dynamic = dynamic
            self._cached_local_safe = local_safe
        return dynamic, local_safe

    def _safe_host_pairs(self) -> tuple[tuple[str, str], ...]:
        env_key = (
            os.environ.get("GIT_CONFIG_GLOBAL"),
            os.environ.get("GIT_CONFIG_NOSYSTEM"),
            os.environ.get("XDG_CONFIG_HOME"),
        )
        if env_key != self._cached_host_env:
            self._cached_host_pairs = probe_safe_host_config(
                project=self.info.root, timeout=min(self.timeout_seconds, 5.0)
            )
            self._cached_host_env = env_key
        return self._cached_host_pairs

    def _build_overrides(
        self,
        env: dict[str, str],
        *,
        extra_config: dict[str, str] | None = None,
    ) -> list[str]:
        dynamic, local_safe = self._repo_config_state(env)
        safe_host = host_config_args(self._safe_host_pairs(), skip_keys=local_safe)
        overrides = [
            "-c", f"core.hooksPath={empty_hooks_dir()}",
            *BASE_GIT_OVERRIDES,
            *safe_host,
            *dynamic,
        ]
        if extra_config:
            for key, val in extra_config.items():
                if key not in ("user.name", "user.email"):
                    raise GitOperationForbiddenError(f"sk8r: core Git doesn't override `{key}`.", message_id="core.10f")
                overrides.extend(["-c", f"{key}={val}"])
        return overrides

    def _unstage_intent_to_add(self, paths: list[str]) -> None:
        env = sanitized_git_env()
        overrides = self._build_overrides(env)
        self._exec(["--literal-pathspecs", *overrides, "rm", "--cached", "--quiet", "--", *paths], env=env)

    def run(
        self,
        *args: str,
        extra_config: dict[str, str] | None = None,
        allow_nonzero: bool = False,
    ) -> subprocess.CompletedProcess[bytes]:
        check_command_allowed(args)
        env = sanitized_git_env()
        overrides = self._build_overrides(env, extra_config=extra_config)
        return self._exec(["--literal-pathspecs", *overrides, *args], env=env, allow_nonzero=allow_nonzero)

    def has_commits(self) -> bool:
        return has_commits(self.run)

    def head_commit(self) -> str | None:
        return head_commit(self.run)

    def current_branch(self) -> str | None:
        return current_branch(self.run)

    def local_branches(self) -> tuple[str, ...]:
        return local_branches(self.run)

    def ls_files(self, *paths: str) -> tuple[str, ...]:
        return ls_files(self.run, *paths)

    def history_paths(self) -> frozenset[str]:
        return history_paths(self.run)

    def status(self) -> RepoStatus:
        return repo_status(self.run)

    def read_blob(self, ref: str, relative_path: str, *, max_bytes: int = 262144) -> bytes:
        return read_blob(self.run, ref, relative_path, max_bytes=max_bytes)

    def ahead_behind(self, base_ref: str, head_ref: str = "HEAD") -> tuple[int, int]:
        return ahead_behind(self.run, base_ref, head_ref=head_ref)

    def recent_commits(self, *, limit: int = 10, ref: str = "HEAD") -> tuple[CommitInfo, ...]:
        return recent_commits(self.run, limit=limit, ref=ref)

    def commit(
        self,
        message: str,
        *,
        paths: list[str] | tuple[str, ...] | None = None,
        author_name: str | None = None,
        author_email: str | None = None,
    ) -> str:
        return commit_changes(
            self.info,
            self.run,
            self._unstage_intent_to_add,
            message,
            paths=paths,
            author_name=author_name,
            author_email=author_email,
        )
