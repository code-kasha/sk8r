"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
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

    def test_find_cleans_projects_with_large_package_folders(self) -> None:
        packages = self.root / ".venv" / "lib"
        packages.mkdir(parents=True)
        for number in range(12):
            (packages / f"{number}.py").touch()
        command = "find . -name '*.pyc' -delete"
        with mock.patch.object(nested, "MAX_NESTED_ENTRIES", 10):
            self.assertTrue(self._check(command)[0], self._check(command)[1])
            for number in range(12):
                (self.root / "src" / f"{number}.py").touch()
            allowed, reason = self._check(command)
            self.assertFalse(allowed)
            self.assertIn("too many files", reason)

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

    def test_value_set_after_a_finished_block_is_certain(self) -> None:
        tables = {
            ("bash", True): (
                'if [ -f .env ]; then echo ok; fi; D=build; rm -rf "$D"/*',
                'if [ -f .env ]; then echo ok; else echo no; fi\nD=build\nrm -rf "$D"/*',
                'for x in a b; do echo $x; done; D=build; rm -rf "$D"/*',
                'while false; do { echo hi; }; done; D=build; rm -rf "$D"/*',
                'case "$x" in a|b) echo a;; done) echo b;; esac; D=build; rm -rf "$D"/*',
                'log() { echo "$1"; }; D=build; rm -rf "$D"/*',
                'function log { echo hi; }; D=build; rm -rf "$D"/*',
                'if a; then echo x > out.txt; fi; export D=build; rm -rf "$D"/*',
                'echo x > out.txt; D=build; rm -rf "$D"/*',
            ),
            ("bash", False): (
                'if a; then if b; then echo; fi; D=build; fi; rm -rf "$D"/*',
                'if a; then echo fi; D=build; fi; rm -rf "$D"/*',
                'if a; then echo "}"; D=build; fi; rm -rf "$D"/*',
                'a && { echo }; D=build; }; rm -rf "$D"/*',
                'case "$x" in a) echo;; done) D=build;; esac; rm -rf "$D"/*',
                'case "$x" in\na) echo;;\nfi) D=build;;\nesac; rm -rf "$D"/*',
                'while a; do echo; D=build; done; rm -rf "$D"/*',
                'if a; then b; fi && D=build; rm -rf "$D"/*',
                'f() { D=build; }; rm -rf "$D"/*',
                '(case x in a) echo;; esac; D=build); rm -rf "$D"/*',
                'D=build | cat; rm -rf "$D"/*',
                'D=build & rm -rf "$D"/*',
                'if a; then "fi"; D=build; fi; rm -rf "$D"/*',
                'if a; then export D=build; fi; rm -rf "$D"/*',
                'a && declare D=build; rm -rf "$D"/*',
                'export D=build | cat; rm -rf "$D"/*',
                'if a; then echo x > fi; D=build; fi; rm -rf "$D"/*',
            ),
            ("powershell", True): (
                "if ($env:CI) { Write-Host 'ci' }; $d = 'build'; Remove-Item \"$d/*\" -Recurse",
                "if ($a) { b } else { c }\n$d = 'build'; Remove-Item \"$d/*\" -Recurse",
                "try { a } catch { b }; $d = 'build'; Remove-Item \"$d/*\" -Recurse",
            ),
            ("powershell", False): (
                "if ($a) { if ($b) { c }; $d = 'build' }; Remove-Item \"$d/*\" -Recurse",
                "if ($a) { b } else { $d = 'build' }; Remove-Item \"$d/*\" -Recurse",
                "$d = 'build' | Out-Null; Remove-Item \"$d/*\" -Recurse",
            ),
        }
        for (shell, allowed), commands in tables.items():
            for command in commands:
                with self.subTest(shell=shell, command=command):
                    self.assertEqual(self._check(command, shell)[0], allowed, self._check(command, shell)[1])


if __name__ == "__main__":
    unittest.main()
