"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High)
Date: 2026-12-26
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sk8r.guard.commands import check_command


class GuardSafeTextCommandsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve() / "repo"
        self.repo.mkdir()
        (self.repo / ".git").mkdir()
        (self.repo / "sk8r.toml").write_text("schema_version = 1\n", encoding="utf-8")

    def _allowed(self, command: str, *, shell: str = "bash") -> bool:
        return check_command(command, shell=shell, cwd=self.repo, project_root=self.repo).allowed

    def test_safe_sed_awk_pytest_gh_and_printf_pass_while_exec_forms_stay_stopped(self) -> None:
        bash_allowed = [
            "sed -n '/rm -rf/p' a.md",
            "sed -nE '/rm -rf/!p' a.md",
            "sed '/rm -rf/d' a.md",
            "sed 's/rm -rf/safe/g' a.md",
            "sed -n -e '/rm -rf/p' a.md",
            "awk '/rm -rf/' a.md",
            "awk '!/rm -rf/ { print NR, $0 }' a.md",
            "awk -F: '/rm -rf|mv / { print $1 }' a.md",
            'pytest -k "rm -rf"',
            'pytest -q -k"rm -rf or mv" tests/',
            'pytest -m "not rm -rf" tests/',
        ]
        bash_denied = [
            "sed 'e rm -rf .git' a.md",
            "sed '1e rm -rf .git' a.md",
            "sed '/x/e rm -rf .git' a.md",
            "sed 's/.*/rm -rf .git/e' a.md",
            "sed 's/a/rm -rf .git/ge' a.md",
            "sed 's/rm -rf/x/w sk8r.toml' a.md",
            "sed -n '/rm -rf/w sk8r.toml' a.md",
            "sed -i 's/rm -rf/x/' a.md",
            "sed -f script.sed '/rm -rf/p'",
            "sed '{ /rm -rf/p; e rm -rf .git }' a.md",
            "sed -n '/rm -rf/p' 'rm -rf .git'",
            "awk 'BEGIN { system(\"rm -rf .git\") }'",
            "awk '/rm -rf/ { system(\"rm -rf .git\") }' a.md",
            "awk 'BEGIN { \"rm -rf .git\" | getline }'",
            "awk '{ print \"rm -rf .git\" | \"sh\" }' a.md",
            "awk '{ print \"rm -rf .git\" |& \"sh\" }' a.md",
            "awk '{ print \"x\" > \"sk8r.toml\" } /rm -rf/' a.md",
            "awk 'BEGIN { f=\"system\"; @f(\"rm -rf .git\") }'",
            "awk '1 / system(\"rm -rf .git\") /' a.md",
            "awk -f evil.awk '/rm -rf/'",
            "awk '/rm -rf/' 'rm -rf .git'",
            'pytest -o "rm -rf .git"',
        ]
        ps_allowed = [
            'gh pr create --body "fix rm -rf .git"',
            'printf "rm -rf .git"',
            'pytest -k "rm -rf"',
            "sed -n '/rm -rf/p' a.md",
            "awk '/rm -rf/' a.md",
            '"rm -rf" -eq $name',
            '5 -ne 4',
            "$name -eq 'rm -rf x'",
            "(Get-Item x).Name -eq 'rm -rf x'",
            "[string]$name -ne 'rm -rf x'",
        ]
        ps_denied = [
            "sed -ne 'e rm -rf .git' a.md",
            ".\\sed.exe -ne 'e rm -rf .git' a.md",
            "sed 's/.*/rm -rf .git/e' a.md",
            "awk 'BEGIN { system(\"rm -rf .git\") }'",
            'pytest -o "rm -rf .git"',
        ]
        gh_allowed = [
            'gh pr create --body "fix rm -rf .git"',
            'gh issue comment 5 --body "rm -rf .git"',
            'gh api repos/a/b/issues -f body="rm -rf .git"',
            'gh alias set co "pr checkout"',
            "gh alias list",
        ]
        gh_denied = [
            'gh alias set boom --shell "rm -rf .git"',
            'gh alias set boom "!rm -rf .git"',
            "gh alias set boom --shell -",
            "gh.exe alias import -",
            'gh myaddon "rm -rf .git"',
            'gh config set editor "rm -rf .git"',
        ]
        for shell in ("bash", "powershell"):
            for cmd in (*gh_allowed, *gh_denied):
                with self.subTest(shell=shell, gh=cmd):
                    self.assertEqual(self._allowed(cmd, shell=shell), cmd in gh_allowed)
        for cmd in bash_allowed:
            with self.subTest(bash_allowed=cmd):
                self.assertTrue(self._allowed(cmd, shell="bash"))
        for cmd in bash_denied:
            with self.subTest(bash_denied=cmd):
                self.assertFalse(self._allowed(cmd, shell="bash"))
        for cmd in ps_allowed:
            with self.subTest(ps_allowed=cmd):
                self.assertTrue(self._allowed(cmd, shell="powershell"))
        for cmd in ps_denied:
            with self.subTest(ps_denied=cmd):
                self.assertFalse(self._allowed(cmd, shell="powershell"))


if __name__ == "__main__":
    unittest.main()
