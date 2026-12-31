"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High)
Date: 2026-12-31
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sk8r.guard.commands import check_command
from sk8r.trucks.shared.explanations import from_decision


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

    def test_only_literal_sk8r_record_text_is_exempt(self) -> None:
        tools = self.repo.parent / "tools"
        tools.mkdir()
        program = tools / ("sk8r.exe" if os.name == "nt" else "sk8r")
        program.touch(mode=0o755)
        text = '"Move rm the walk"'
        examples = [
            f"sk8r commit -m {text} --path TODO.md --yes",
            """sk8r handoff write --from deepseek --summary "Pulse: T1 'Plan the walk' in progress, """
            """next is T2 'Check the weather'. Walk moved to Sunday because Saturday is stormy """
            """(committed as 8acf6f6 'Move the walk'). Only untracked after.md and notes.md remain." """
            """--next "Check the weather. Don't book." """.rstrip(),
            'sk8r commit -m "feat(walk): move it; tidy up & plan"',
            f"sk8r commit --message {text} --dry-run",
            f"sk8r handoff write --from a --summary {text} --next {text} --notes {text} --ref TODO.md",
            f"sk8r pulse set --in-progress {text} --next {text}",
            f"sk8r log append --actor codex {text}",
        ]
        with patch.dict(os.environ, PATH=str(tools)):
            for shell in ("powershell", "cmd", "bash"):
                for command in examples:
                    self.assertTrue(self._allowed(command, shell=shell), (shell, command))
                for prefix in ("./", "other/", "sk8r ext run ", "unknown ", "env "):
                    self.assertFalse(self._allowed(prefix + examples[0], shell=shell), (shell, prefix))
                for suffix in (" | cat", " && echo ok", " > out", " --path rm", " --path $x"):
                    self.assertFalse(self._allowed(examples[0] + suffix, shell=shell), (shell, suffix))
            for suffix in ("; echo ok", " --path $(rm sk8r.toml)", " --path $env:HOME"):
                self.assertFalse(self._allowed(examples[0] + suffix, shell="powershell"))
            self.assertFalse(self._allowed('sk8r commit -m "Move $(rm sk8r.toml)"', shell="powershell"))
            shadow = self.repo / "bin"
            shadow.mkdir()
            (shadow / program.name).touch(mode=0o755)
            with patch.dict(os.environ, PATH=os.pathsep.join(map(str, (shadow, tools)))):
                self.assertFalse(self._allowed(examples[0], shell="powershell"))
            if os.name == "nt":
                with patch.dict(os.environ, PATHEXT=".EXE;.JS"):
                    (self.repo / "sk8r.js").touch()
                    self.assertFalse(self._allowed(examples[0], shell="cmd"))
                    (self.repo / "sk8r.js").unlink()
            (self.repo / program.name).touch(mode=0o755)
            self.assertFalse(self._allowed(examples[0], shell="powershell"))

    def test_only_fixed_command_words_reach_the_hook(self) -> None:
        for word in (
            "move", "del", "rm", "rd", "erase", "mv", "ren", "rename", "ri", "mi", "rni",
            "remove-item", "move-item", "rename-item", "unlink", "shred", "rmdir",
        ):
            command = f'private-tool "{word.upper()} private-name"'
            decision = check_command(command, shell="powershell", cwd=self.repo)
            self.assertEqual(decision.code, "unclear_command_target")
            reply = from_decision(decision).text()
            self.assertIn(f"The word `{word}`", reply)
            self.assertNotIn("private", reply)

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
