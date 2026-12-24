"""
Written by: Claude Opus 5.6
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sk8r.guard.commands import check_command, nested


class GuardCommandsNestedProjectTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "proj"
        for name in ("proj/build/out", "proj/src", "work/near", "work/a/b/c/deep", "work/plain/x", "empty"):
            (self.home / name).mkdir(parents=True)
        for name in ("proj", "work/near", "work/a/b/c/deep"):
            (self.home / name / "sk8r.toml").write_text("[agents]\n", encoding="utf-8")

    def _check(self, command: str, shell: str = "bash") -> tuple[bool, str]:
        decision = check_command(command, shell=shell, cwd=self.root, project_root=self.root)
        return decision.allowed, decision.reason

    def test_folder_that_holds_another_project_is_stopped_at_any_depth(self) -> None:
        for command in (
            "rm -rf ../work",
            "rm -rf ../work/",
            "rm -rf ../work/a",
            "rm -rf ../work/a/b/c",
            "rm -rf ../work/a/*",
            "rm -rf ../work/*/b",
            "rm -rf ../work/**/c",
            "rm -rf ../w*",
            "mv ../work/a ../empty/a",
            "find ../work/a -delete",
            'rm -rf "../work/a/$name"',
            "cd ../work && rm -rf a",
        ):
            with self.subTest(command=command):
                allowed, reason = self._check(command)
                self.assertFalse(allowed)
                self.assertIn("another sk8r project", reason)
        for command in ("Remove-Item ../work/a -Recurse", "Move-Item ../work/a ../empty", "Remove-Item ../work/* -Recurse"):
            with self.subTest(command=command):
                self.assertFalse(self._check(command, "powershell")[0])

    def test_other_folders_can_still_be_deleted(self) -> None:
        for command in (
            "rm -rf build",
            "rm -rf build/*",
            "rm -rf ../work/plain",
            "rm -rf ../work/pl*",
            "rm -rf ../empty",
            "rm -rf ../missing",
            "mv ../work/plain ../empty/",
            "mv build ../work/a/",
        ):
            with self.subTest(command=command):
                self.assertEqual(self._check(command)[0], True, self._check(command)[1])

    def test_package_folders_are_not_searched(self) -> None:
        for name in ("node_modules", ".venv"):
            inside = self.root / name / "package"
            inside.mkdir(parents=True)
            (inside / "sk8r.toml").write_text("", encoding="utf-8")
            with self.subTest(name=name):
                self.assertTrue(self._check(f"rm -rf {name}")[0])

    def test_folder_too_large_to_search_is_stopped(self) -> None:
        for number in range(12):
            (self.root / "build" / f"{number}.txt").touch()
        with mock.patch.object(nested, "MAX_NESTED_ENTRIES", 10):
            allowed, reason = self._check("rm -rf build")
            self.assertFalse(allowed)
            self.assertIn("too many files", reason)
        self.assertTrue(self._check("rm -rf build")[0])

    def test_linked_folders_do_not_loop(self) -> None:
        for target, allowed in ((self.root / "build", True), (self.home / "work" / "a", os.name != "nt")):
            link = self.root / "build" / "link"
            if os.name == "nt":
                subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
            else:
                link.symlink_to(target, target_is_directory=True)
            with self.subTest(target=target.name):
                self.assertEqual(self._check("rm -rf build")[0], allowed)
            link.rmdir() if os.name == "nt" else link.unlink()


if __name__ == "__main__":
    unittest.main()
