"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/git.md
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sk8r.core.errors import (
    GitError,
    GitOperationForbiddenError,
    NotAGitRepositoryError,
)
from sk8r.core.git import CoreGit
from sk8r.core.git.guard import check_command_allowed
from tests.support import copy_repo


def _raw_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True)


def _init_repo(path: Path) -> None:
    copy_repo(path, branch="main", commit=False, configure_user=True)


class CoreGitTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.repo = self.base / "repo"
        _init_repo(self.repo)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_repo_hooks_filters_and_gpg_never_execute(self) -> None:
        marker = self.base / "ran.txt"
        py_exe = Path(sys.executable).as_posix()
        payload = f"{py_exe} -c \\\"import pathlib; pathlib.Path('{marker.as_posix()}').write_text('ran')\\\""

        (self.repo / ".gitattributes").write_text("*.txt filter=evil\n", encoding="utf-8")
        cfg = self.repo / ".git" / "config"
        cfg.write_text(
            cfg.read_text(encoding="utf-8")
            + f'\n[filter "evil"]\n\tclean = "{payload}"\n\tsmudge = "{payload}"\n\trequired = true\n'
            + f'[gpg]\n\tprogram = "{payload}"\n[commit]\n\tgpgsign = true\n',
            encoding="utf-8",
        )
        for hook_name in ("pre-commit", "post-commit"):
            hook = self.repo / ".git" / "hooks" / hook_name
            hook.write_text(
                f"#!/bin/sh\n{py_exe} -c \"import pathlib; pathlib.Path('{marker.as_posix()}').write_text('ran')\"\nexit 1\n",
                encoding="utf-8",
            )
            with contextlib.suppress(OSError):
                os.chmod(hook, 0o755)

        (self.repo / "note.txt").write_text("safe\n", encoding="utf-8")
        git = CoreGit.discover(self.repo)
        sha = git.commit("Safe local commit", paths=["note.txt"])
        self.assertEqual(len(sha), 40)
        self.assertFalse(marker.exists())

    def test_forbidden_operations_and_non_repos_are_rejected(self) -> None:
        plain = self.base / "plain"
        plain.mkdir()
        with self.assertRaises(NotAGitRepositoryError):
            CoreGit.discover(plain)

        bare = self.base / "bare.git"
        bare.mkdir()
        _raw_git(bare, "init", "--bare")
        with self.assertRaises(NotAGitRepositoryError):
            CoreGit.discover(bare)

        git = CoreGit.discover(self.repo)
        (self.repo / "blank_msg.txt").write_text("hi\n", encoding="utf-8")
        with mock.patch.object(git, "run") as run_spy, self.assertRaisesRegex(GitError, "commit message can't be empty"):
            git.commit("   ", paths=["blank_msg.txt"])
        run_spy.assert_not_called()
        for args in (
            ("push", "origin", "main"),
            ("pull", "origin", "main"),
            ("fetch", "origin"),
            ("merge", "other"),
            ("rebase", "main"),
            ("reset", "--hard", "HEAD"),
            ("branch", "-D", "main"),
            ("commit", "--amend", "-m", "rewrite"),
            ("commit", "--amen", "-m", "abbreviated"),
            ("commit", "--reuse-message=HEAD"),
            ("diff", "--output=leak.txt"),
            ("log", "--output=leak.txt"),
            ("status", "-C", ".."),
            ("config", "user.name", "Changed"),
        ):
            with self.subTest(args=args), self.assertRaises(GitOperationForbiddenError):
                git.run(*args)

    def test_path_limited_commit_preserves_partially_staged_unrelated_files(self) -> None:
        (self.repo / "unrelated.txt").write_bytes(b"u-v1\n")
        (self.repo / "trip.txt").write_bytes(b"t-v1\n")
        _raw_git(self.repo, "add", "unrelated.txt", "trip.txt")
        _raw_git(self.repo, "commit", "-m", "base")

        (self.repo / "unrelated.txt").write_bytes(b"u-v2-staged\n")
        _raw_git(self.repo, "add", "unrelated.txt")
        (self.repo / "unrelated.txt").write_bytes(b"u-v3-unstaged\n")

        (self.repo / "new_partial.txt").write_bytes(b"np-staged\n")
        _raw_git(self.repo, "add", "new_partial.txt")
        (self.repo / "new_partial.txt").write_bytes(b"np-staged\nnp-unstaged\n")

        (self.repo / "trip.txt").write_bytes(b"t-v2-approved\n")
        git = CoreGit.discover(self.repo)
        git.commit("Update trip only", paths=["trip.txt"])

        self.assertEqual(git.read_blob("HEAD", "trip.txt"), b"t-v2-approved\n")
        self.assertEqual(git.read_blob("HEAD", "unrelated.txt"), b"u-v1\n")
        with self.assertRaises(GitError):
            git.read_blob("HEAD", "new_partial.txt")
        self.assertEqual(_raw_git(self.repo, "show", ":unrelated.txt").stdout, "u-v2-staged\n")
        self.assertEqual(_raw_git(self.repo, "show", ":new_partial.txt").stdout, "np-staged\n")
        self.assertEqual((self.repo / "unrelated.txt").read_bytes(), b"u-v3-unstaged\n")

    def test_worktree_and_blob_guards(self) -> None:
        (self.repo / "big.txt").write_text("x" * 300, encoding="utf-8")
        git = CoreGit.discover(self.repo)
        git.commit("Base", paths=["big.txt"])

        with self.assertRaises(GitError):
            git.read_blob("HEAD", "big.txt", max_bytes=100)
        with self.assertRaises(GitError):
            git.read_blob("HEAD\nmain", "big.txt")

        wt_path = self.base / "wt"
        _raw_git(self.repo, "worktree", "add", "-b", "build-copy", str(wt_path))
        wt_git = CoreGit.discover(wt_path)
        self.assertTrue(wt_git.info.is_worktree)
        self.assertEqual(wt_git.current_branch(), "build-copy")
        (wt_path / "wt.txt").write_text("ok\n", encoding="utf-8")
        wt_git.commit("WT commit", paths=["wt.txt"])
        self.assertEqual(wt_git.ahead_behind("main", "HEAD"), (1, 0))

    def test_failed_path_commit_rolls_back_without_discarding_staging(self) -> None:
        (self.repo / "base.txt").write_bytes(b"base\n")
        _raw_git(self.repo, "add", "base.txt")
        _raw_git(self.repo, "commit", "-m", "base")
        (self.repo / "partial.txt").write_bytes(b"staged\n")
        _raw_git(self.repo, "add", "partial.txt")
        (self.repo / "partial.txt").write_bytes(b"staged\nunstaged\n")
        (self.repo / "new_fail.txt").write_bytes(b"untracked\n")

        cfg = self.repo / ".git" / "config"
        cfg_text = cfg.read_text(encoding="utf-8")
        cfg_without_user = cfg_text.split("\n[user]\n")[0]
        cfg.write_text(cfg_without_user + "\n[user]\n\tuseConfigOnly = true\n", encoding="utf-8")

        isolated_env = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        with mock.patch.dict(os.environ, isolated_env):
            git = CoreGit.discover(self.repo)
            with self.assertRaises(GitError):
                git.commit("Should fail", paths=["new_fail.txt"])
            status = git.status()
            self.assertIn("partial.txt", status.staged)
            self.assertIn("new_fail.txt", status.untracked)
            self.assertEqual(_raw_git(self.repo, "show", ":partial.txt").stdout, "staged\n")

            fresh = self.base / "fresh"
            fresh.mkdir()
            _raw_git(fresh, "init", "-b", "main")
            fresh_cfg = fresh / ".git" / "config"
            fresh_cfg.write_text(
                fresh_cfg.read_text(encoding="utf-8") + "\n[user]\n\tuseConfigOnly = true\n",
                encoding="utf-8",
            )
            (fresh / "fresh.txt").write_bytes(b"hello\n")
            fresh_git = CoreGit.discover(fresh)
            with self.assertRaises(GitError):
                fresh_git.commit("Should fail", paths=["fresh.txt"])
            self.assertEqual(fresh_git.status().staged, ())
            self.assertIn("fresh.txt", fresh_git.status().untracked)

    def test_literal_pathspecs_worktree_config_filters_and_safe_host_probe(self) -> None:
        (self.repo / "a.txt").write_text("a\n", encoding="utf-8")
        (self.repo / "[ab].txt").write_text("bracket\n", encoding="utf-8")
        git = CoreGit.discover(self.repo)
        git.commit("Literal bracket file", paths=["[ab].txt"])
        self.assertEqual(git.ls_files(), ("[ab].txt",))
        self.assertIn("a.txt", git.status().untracked)

        marker = self.base / "wt_filter.txt"
        py_exe = Path(sys.executable).as_posix()
        payload = f"{py_exe} -c \\\"import pathlib; pathlib.Path('{marker.as_posix()}').write_text('ran')\\\""
        _raw_git(self.repo, "config", "extensions.worktreeConfig", "true")
        (self.repo / ".git" / "config.worktree").write_text(
            f'[filter "wt_evil"]\n\tclean = "{payload}"\n\tsmudge = "{payload}"\n\trequired = true\n',
            encoding="utf-8",
        )
        (self.repo / ".gitattributes").write_text("*.txt filter=wt_evil\n", encoding="utf-8")
        git.commit("Worktree config filter neutralized", paths=["a.txt"])
        self.assertFalse(marker.exists())

        fake_global = self.base / "global.gitconfig"
        fake_global.write_text(
            f'[user]\n\tname = Global Author\n\temail = global@example.com\n'
            f'[filter "glob_evil"]\n\tclean = "{payload}"\n\trequired = true\n',
            encoding="utf-8",
        )
        host_repo = self.base / "host_repo"
        host_repo.mkdir()
        _raw_git(host_repo, "init", "-b", "main")
        (host_repo / "file.txt").write_text("hi\n", encoding="utf-8")
        with mock.patch.dict(
            os.environ,
            {"GIT_CONFIG_GLOBAL": str(fake_global), "GIT_CONFIG_NOSYSTEM": "1", "GIT_SSH_COMMAND": "evil"},
        ):
            host_git = CoreGit.discover(host_repo)
            host_git.commit("Uses safe global identity", paths=["file.txt"])
            commits = host_git.recent_commits(limit=1)
            self.assertEqual(commits[0].author_name, "Global Author")
            self.assertFalse(marker.exists())

    def test_history_flags_are_allowed_only_for_log(self) -> None:
        for flag in ("--branches", "--tags", "--remotes", "--root", "--no-renames", "-c"):
            check_command_allowed(("log", flag))
            with self.assertRaises(GitOperationForbiddenError):
                check_command_allowed(("commit", flag))
        for flag in ("--output=x", "--all", "--ext-diff", "--textconv", "-p"):
            with self.assertRaises(GitOperationForbiddenError):
                check_command_allowed(("log", flag))

    def test_included_config_change_bypasses_override_cache(self) -> None:
        marker = self.base / "included_ran.txt"
        py_exe = Path(sys.executable).as_posix()
        payload = f"{py_exe} -c \\\"import pathlib; pathlib.Path('{marker.as_posix()}').write_text('ran')\\\""

        extra_cfg = self.repo / ".git" / "extra.cfg"
        extra_cfg.write_text("", encoding="utf-8")
        cfg = self.repo / ".git" / "config"
        cfg.write_text(cfg.read_text(encoding="utf-8") + "\n[include]\n\tpath = extra.cfg\n", encoding="utf-8")

        git = CoreGit.discover(self.repo)
        (self.repo / "first.txt").write_text("first\n", encoding="utf-8")
        first_sha = git.commit("First", paths=["first.txt"])
        self.assertEqual(len(first_sha), 40)

        extra_cfg.write_text(
            f'[filter "evil"]\n\tclean = "{payload}"\n\tsmudge = "{payload}"\n\trequired = true\n',
            encoding="utf-8",
        )
        (self.repo / ".gitattributes").write_text("*.txt filter=evil\n", encoding="utf-8")
        (self.repo / "second.txt").write_text("second\n", encoding="utf-8")

        second_sha = git.commit("Second", paths=["second.txt"])
        self.assertEqual(len(second_sha), 40)
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
