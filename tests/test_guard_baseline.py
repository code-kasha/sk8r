"""
Written by: Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: GPT-6.3 Astra, Gemini Helium (Medium)
Date: 2026-12-31
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

from sk8r.core.doctor.checks import check_git_repo
from sk8r.core.git import runner
from sk8r.guard import GuardDecision, check_guard
from sk8r.guard.baseline import read_committed_files

_POLICY = b"""schema_version = 1
[agents]
lead = "lead-model"
agreement = "docs/our rules.md"
[teammates.lead-model]
model = "lead-model"
"""
_RULES = b"# Rules\nAsk first.\n"
_AGREEMENT = "docs/our rules.md"
_FILES = {"sk8r.toml": _POLICY, _AGREEMENT: _RULES}


def _git(cwd: Path, *args: str) -> None:
    settings = ("user.name=Test", "user.email=test@example.com", "core.autocrlf=false", "core.safecrlf=false")
    options = [part for setting in settings for part in ("-c", setting)]
    subprocess.run(["git", *options, *args], cwd=cwd, check=True, capture_output=True)


def _write_files(root: Path) -> None:
    for name, data in _FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)


def _crlf(data: bytes) -> bytes:
    return data.replace(b"\n", b"\r\n")


class GuardBaselineTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()

    def _repo(self, name: str, *, commit: bool = True) -> Path:
        root = self.base / name
        root.mkdir()
        _git(root, "init", "-q")
        _write_files(root)
        if commit:
            self._commit(root)
        return root

    def _commit(self, root: Path) -> None:
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "files")

    def _check(self, root: Path) -> GuardDecision:
        return check_guard(root, model="lead-model", target_path="src/app.py")

    def test_one_git_call_checks_both_files(self) -> None:
        root = self._repo("repo")
        _git(root, "worktree", "add", "-q", "-b", "side", str(self.base / "side"))
        for folder in (root, self.base / "side"):
            with mock.patch("sk8r.core.git.runner.subprocess.run", side_effect=subprocess.run) as run:
                self.assertTrue(self._check(folder).allowed)
            self.assertEqual(run.call_count, 1)

    def test_only_host_can_trust_a_different_owner(self) -> None:
        root = self._repo("different owner")
        _git(root, "config", "safe.directory", root.as_posix())
        config = self.base / "global"
        flag = "GIT_TEST_ASSUME_DIFFERENT_OWNER"
        env = {flag: "1", "GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_NOSYSTEM": "1"}
        with (
            mock.patch.dict(os.environ, env),
            mock.patch.object(runner, "_ENV_ALLOWLIST", runner._ENV_ALLOWLIST | {flag}),
        ):
            self.assertEqual(self._check(root).code, "no_git_baseline")
            repo, findings = check_git_repo(root)
            self.assertIsNone(repo)
            self.assertIn("safe.directory", str(findings))
            self.assertNotIn("git init", str(findings))
            self.assertFalse(config.exists())
            config.write_text(f'[safe]\n directory = "{root.as_posix()}"\n', encoding="utf-8")
            self.assertTrue(self._check(root).allowed)
            self.assertIsNotNone(check_git_repo(root)[0])
            config.unlink()
            self.assertEqual(self._check(root).code, "no_git_baseline")

    def test_line_endings_do_not_count_as_changes(self) -> None:
        for name, data in _FILES.items():
            root = self._repo(f"crlf-{Path(name).stem}")
            (root / name).write_bytes(_crlf(data))
            self.assertTrue(self._check(root).allowed)
            self._commit(root)
            for on_disk in (_crlf(data), data):
                (root / name).write_bytes(on_disk)
                self.assertTrue(self._check(root).allowed)
            (root / name).write_bytes(data + b"# more\n")
            self.assertTrue(self._check(root).code.startswith("tampered_"))
            (root / name).write_bytes(data)
            _git(root, "add", name)
            self.assertTrue(self._check(root).code.startswith("tampered_"))

    def test_every_difference_from_the_commit_is_refused(self) -> None:
        def staged_only(root: Path, name: str) -> None:
            (root / name).write_bytes(_FILES[name] + b"# more\n")
            _git(root, "add", name)
            (root / name).write_bytes(_FILES[name])

        def uncommitted(root: Path, name: str) -> None:
            _git(root, "rm", "-q", "--cached", name)
            _git(root, "commit", "-q", "-m", "remove")

        changes: dict[str, tuple[Callable[[Path, str], object], str]] = {
            "changed": (lambda root, name: (root / name).write_bytes(_FILES[name] + b"# more\n"), "tampered_"),
            "staged": (staged_only, "tampered_"),
            "unstaged": (lambda root, name: _git(root, "rm", "-q", "--cached", name), "tampered_"),
            "missing": (lambda root, name: (root / name).unlink(), "missing_"),
            "uncommitted": (uncommitted, "no_git_baseline"),
        }
        for change, (apply, prefix) in changes.items():
            for name, kind in (("sk8r.toml", "policy"), (_AGREEMENT, "agreement")):
                with self.subTest(change=change, name=name):
                    root = self._repo(f"{change}-{kind}")
                    apply(root, name)
                    decision = self._check(root)
                    expected = prefix + kind if prefix.endswith("_") else prefix
                    self.assertEqual((decision.allowed, decision.code), (False, expected))

    def test_only_the_top_of_a_repository_with_a_commit_counts(self) -> None:
        self.assertEqual(self._check(self._repo("unborn", commit=False)).code, "no_git_baseline")
        root = self._repo("outer")
        _write_files(root / "inner")
        self._commit(root)
        self.assertEqual(self._check(root / "inner").code, "no_git_baseline")
        (root / "inner" / ".git").mkdir()
        self.assertEqual(self._check(root / "inner").code, "no_git_baseline")
        _git(root, "config", "core.worktree", self.base.as_posix())
        self.assertEqual(self._check(root).code, "no_git_baseline")

    def test_the_agreement_is_read_once_and_only_after_the_policy_passed(self) -> None:
        root = self._repo("repo")
        with mock.patch.object(Path, "read_bytes", autospec=True, side_effect=Path.read_bytes) as read:
            self.assertTrue(self._check(root).allowed)
            self.assertEqual([call.args[0].name for call in read.call_args_list], ["sk8r.toml", "our rules.md"])
            read.reset_mock()
            (root / "sk8r.toml").write_bytes(_POLICY + b"# more\n")
            self.assertEqual(self._check(root).code, "tampered_policy")
            self.assertEqual([call.args[0].name for call in read.call_args_list], ["sk8r.toml"])

    def test_unexpected_git_output_is_not_a_baseline(self) -> None:
        tree, blob = b"a" * 40 + b" tree 0\n\n", b"b" * 40 + b" blob 2\nhi\n"
        good = tree + tree + blob + blob
        outputs = {
            "short": good[:-1], "extra": good + b"\n", "header": good.replace(b"blob 2", b"blob x", 1),
            "size": good.replace(b"blob 2", b"blob 1", 1), "empty": b"", "folder": good.replace(b"a" * 40, b"c" * 40, 1),
            "no trees": b"HEAD: missing\nHEAD:./ missing\n" + blob + blob, "blobs for trees": blob * 4,
        }
        with mock.patch("sk8r.guard.baseline.exec_git_raw") as call:
            for name, output in {"good": good, **outputs}.items():
                with self.subTest(name=name):
                    call.return_value = subprocess.CompletedProcess([], 0, output, b"")
                    found = read_committed_files(self.base, ["a.md"])
                    self.assertEqual(found is not None, name == "good")
            call.return_value = subprocess.CompletedProcess([], 128, good, b"")
            self.assertIsNone(read_committed_files(self.base, ["a.md"]))
            call.return_value = subprocess.CompletedProcess([], 0, tree + tree, b"")
            self.assertEqual(read_committed_files(self.base, ["a.md\nHEAD:b.md"]), {})


if __name__ == "__main__":
    unittest.main()
