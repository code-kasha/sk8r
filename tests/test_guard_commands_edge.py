"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6, Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-27
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

from sk8r.guard.commands import check_command

_MANAGED = (".claude/settings.json", ".claude/settings.local.json", ".claude/skills/sk8r/SKILL.md")
_POLICY = """schema_version = 1
[agents]
lead = "lead-model"
agreement = "docs/RULES.md"
[teammates.lead-model]
model = "lead-model"
"""


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _make_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    (root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "RULES.md").write_text("# Rules\n", encoding="utf-8")
    (root / "build").mkdir(exist_ok=True)
    (root / "build" / "out.txt").write_text("x", encoding="utf-8")
    (root / ".claude" / "skills" / "sk8r").mkdir(parents=True, exist_ok=True)
    (root / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    _git(root, "add", "sk8r.toml", "docs/RULES.md")
    _git(root, "commit", "-q", "-m", "init")
    return root


class GuardCommandsEdgeTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = _make_repo(self.base / "repo")
        self.other = _make_repo(self.base / "other")

    def _check(self, cmd: str, *, shell: str = "bash", cwd: Path | None = None) -> tuple[bool, str, str]:
        decision = check_command(
            cmd,
            shell=shell,
            cwd=cwd or self.repo,
            project_root=self.repo,
            protected_files=_MANAGED,
        )
        return decision.allowed, decision.code, decision.reason

    def test_group_a_bash_bypasses_are_stopped(self) -> None:
        heredoc_cmd = "git commit -m \"$(cat <<'EOF'\nIt's fine\nEOF\n)\" && rm -rf .git"
        cases = [
            "(cd build && ls); rm -rf *",
            "pushd build; ls; popd; rm -rf *",
            "cd build && cd - && rm -rf *",
            "rm -rf {build,.git}",
            "rm -rf .{git,cache}",
            "if rm -rf .git; then echo ok; fi",
            "elif rm -rf .git; then echo ok; fi",
            "while rm -rf .git; do break; done",
            "until rm -rf .git; do break; done",
            "! rm -rf .git",
            "if ! rm -rf .git; then echo ok; fi",
            heredoc_cmd,
            "bash -ec 'rm -rf .git'",
            "sh -euxc 'rm -rf .git'",
            'eval "rm -rf .git"',
            "env -S 'rm -rf .git'",
            "echo .git | xargs sudo rm -rf",
            "echo .git | xargs bash -c 'rm -rf \"$1\"' _",
            "cmd //c rd /s /q .git",
            "mv -t.git a.txt",
            "mv -ft .git a.txt",
            "find -L .. -delete",
            "rm -rf build/*/../../.git",
        ]
        for cmd in cases:
            with self.subTest(cmd=cmd):
                allowed, _, _ = self._check(cmd, shell="bash")
                self.assertFalse(allowed)

    def test_xargs_keeps_the_command_after_optional_values(self) -> None:
        for options in (
            "-e", "-0e", "-i", "-l", "--eof", "--replace", "--max-lines",
            "-eSTOP", "-i{}", "-l2", "--eof=STOP", "--replace={}", "--max-lines=2",
        ):
            with self.subTest(options=options):
                self.assertEqual(self._check(f"xargs {options} rm -f {{}}")[1], "unclear_command_target")
                self.assertTrue(self._check(f"xargs {options} echo {{}}")[0])

    def test_xargs_checks_nested_commands_without_treating_data_as_code(self) -> None:
        for cmd in (
            "xargs -- doas rm -rf .git",
            "xargs xargs -e rm",
            "xargs -0n 1 sudo mv",
            "xargs -I {} env doas rm {}",
            "xargs --process-slot-var SLOT git rm",
            "xargs rg --pre=sh pattern",
            "xargs --unknown-option echo",
            "xargs --max-a=2 echo",
            "xargs -n",
            'xargs "$UNRESOLVED_TOOL"',
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(self._check(cmd)[1], "unclear_command_target")
        for cmd in (
            "xargs", "xargs -0n 1 echo rm", "xargs -I rm echo rm",
            "xargs -E rm -L 1 -- echo", "xargs --max-args=2 grep rm", "xargs -- rg -- --pre",
        ):
            with self.subTest(cmd=cmd):
                self.assertTrue(self._check(cmd)[0])

    def test_group_a_powershell_bypasses_are_stopped(self) -> None:
        root_str = str(self.repo)
        cases = [
            "Push-Location build; ls; Pop-Location; Remove-Item * -Recurse",
            "Remove-Item -Path:.git -Recurse",
            "Remove-Item -LiteralPath:.git -Recurse",
            "Remove-Item -Pa .git",
            "Move-Item -Path a.txt -Destination:sk8r.toml",
            "Remove-Item ('.git') -Recurse",
            "Remove-Item (Join-Path $PWD .git)",
            "Remove-Item (Get-Item .git).FullName",
            "$x = Remove-Item .git -Recurse",
            "foreach ($d in Get-ChildItem) { Remove-Item $d }",
            "Move-Item -Path a.txt, sk8r.toml -Destination docs/",
            "powershell -Command Remove-Item .git -Recurse",
            "pwsh -Command Remove-Item .git -Recurse",
            'iex "Remove-Item .git"',
            'Invoke-Expression "Remove-Item .git"',
            f"Remove-Item Microsoft.PowerShell.Core\\FileSystem::{root_str} -Recurse",
        ]
        for cmd in cases:
            with self.subTest(cmd=cmd):
                allowed, _, _ = self._check(cmd, shell="powershell")
                self.assertFalse(allowed)

    def test_group_b_everyday_commands_are_allowed(self) -> None:
        bash_ok = [
            "mv x . 2>/dev/null",
            "rm -rf build >/dev/null 2>&1",
            "find . -name '*.pyc' -delete",
            "find . -name __pycache__ -type d -exec rm -rf {} +",
            "mv build/* .",
            'bash -c "echo $UNKNOWN"',
            "rm -rf ../*/build",
        ]
        for cmd in bash_ok:
            with self.subTest(shell="bash", cmd=cmd):
                allowed, code, reason = self._check(cmd, shell="bash")
                self.assertTrue(allowed, f"{code}: {reason}")

        ps_ok = [
            "Remove-Item build -Recurse 2>$null",
            "Remove-Item build -Recurse -Confirm:$false",
            "Remove-Item @('build/a','build/b')",
        ]
        for cmd in ps_ok:
            with self.subTest(shell="powershell", cmd=cmd):
                allowed, code, reason = self._check(cmd, shell="powershell")
                self.assertTrue(allowed, f"{code}: {reason}")

    def test_group_b_safety_boundaries_remain_closed(self) -> None:
        bash_no = [
            "find . -name '*.md' -delete",
            "find . -name '.git' -delete",
            "find . -name 'docs' -delete",
            "find . -name '*.pyc' -o -name '.git' -delete",
            "find . -name '*.pyc' -exec rm -rf .git {} +",
            "mv build/* .git",
            "cd build || rm -rf *",
            "cd build || exit 1; rm -rf *",
            "rm -rf ../*/.git",
            "rm -rf ../*/sk8r.toml",
            'bash -c "rm -rf $UNKNOWN"',
        ]
        for cmd in bash_no:
            with self.subTest(shell="bash", cmd=cmd):
                allowed, _, _ = self._check(cmd, shell="bash")
                self.assertFalse(allowed)

    def test_group_c_limits_and_odd_inputs(self) -> None:
        cases = [
            "cd a; cd b; cd c; cd d; cd e; cd f; cd g; cd h; cd i; cd j; cd k; cd l; rm -rf build",
            "rm -f " + " ".join(f"build/f{i}" for i in range(60000)),
            "rm -f " + " ".join(f"build/f{i}*" for i in range(3000)),
            "rm -rf " + "a" * 2_000_000,
        ]
        for idx, cmd in enumerate(cases):
            with self.subTest(case=idx):
                start = time.perf_counter()
                allowed, code, _ = self._check(cmd, shell="bash")
                elapsed = time.perf_counter() - start
                self.assertFalse(allowed)
                self.assertEqual(code, "unclear_command_target")
                self.assertLess(elapsed, 15.0)

        for bad_shell, bad_cwd in ((None, self.repo), (123, self.repo), ("bash", None), ("bash", 123)):
            with self.subTest(shell=bad_shell, cwd=bad_cwd):
                any_shell: Any = bad_shell
                any_cwd: Any = bad_cwd
                decision = check_command("rm -rf .git", shell=any_shell, cwd=any_cwd)
                self.assertFalse(decision.allowed)

    def test_git_objects_wildcard_reports_project_git_history(self) -> None:
        allowed, code, reason = self._check("rm -rf .git/objects/*", shell="bash")
        self.assertFalse(allowed)
        self.assertEqual(code, "protected_command_target")
        self.assertIn("project's Git history", reason)
        self.assertNotIn("another sk8r project", reason)
        if os.name == "nt":
            allowed_ps, _, reason_ps = self._check("Remove-Item .git\\objects\\*", shell="powershell")
            self.assertFalse(allowed_ps)
            self.assertIn("project's Git history", reason_ps)

    def test_cmd_attached_operand_switches_and_unicode_spaces(self) -> None:
        denied = [
            ("cmd", "del sk8r.toml/q"),
            ("cmd", "2>nul del sk8r.toml/q"),
            ("cmd", "erase sk8r.toml/f/q"),
            ("cmd", "rd .git/s/q"),
            ("cmd", "move sk8r.toml/y out.toml"),
            ("cmd", "ren sk8r.toml/x out.toml"),
            ("cmd", "del\u00a0sk8r.toml"),
            ("cmd", "del\u3000sk8r.toml"),
            ("cmd", "del\u2003sk8r.toml"),
            ("cmd", "rd\u000b/s\u000c/q\u00a0.git"),
            ("powershell", 'cmd /c "del sk8r.toml/q"'),
            ("powershell", 'cmd /c "2>nul del sk8r.toml/q"'),
            ("powershell", 'cmd /c "del\u00a0sk8r.toml"'),
        ]
        for shell, cmd in denied:
            with self.subTest(shell=shell, cmd=cmd):
                self.assertFalse(self._check(cmd, shell=shell)[0])
        for ok in ("del build/out.txt", "del build/q", "2>nul del build/q"):
            with self.subTest(ok=ok):
                self.assertTrue(self._check(ok, shell="cmd")[0])

    def test_rg_pre_is_stopped_while_plain_searches_stay_allowed(self) -> None:
        for shell in ("bash", "powershell"):
            for bad in ("rg --pre rm x sk8r.toml", "rg --pre=rm x sk8r.toml", "rg -n --pre=sh x sk8r.toml"):
                with self.subTest(shell=shell, bad=bad):
                    self.assertFalse(self._check(bad, shell=shell)[0])
            for ok in ('rg "rm -rf" src', "rg -- --pre src", "rg -- '--pre=rm' src"):
                with self.subTest(shell=shell, ok=ok):
                    self.assertTrue(self._check(ok, shell=shell)[0])

    def test_bash_leading_redirect_preserves_cd_and_command(self) -> None:
        for bad in (
            ">/dev/null cd .. && rm -rf repo",
            "2>/dev/null cd .. && rm -rf repo",
            ">/dev/null rm -rf .git",
            "echo ok && >/dev/null rm -rf .git",
        ):
            with self.subTest(bad=bad):
                self.assertFalse(self._check(bad, shell="bash")[0])
        for ok in (">/dev/null", ">/dev/null rm -rf build", "echo ok && >/dev/null rm -rf build"):
            with self.subTest(ok=ok):
                self.assertTrue(self._check(ok, shell="bash")[0])

    def test_start_wrapper_unwraps_inner_command(self) -> None:
        for shell in ("bash", "cmd", "powershell"):
            for bad in (
                "start /b /wait cmd /c del sk8r.toml",
                'start "" /b /wait cmd /c del,sk8r.toml',
                "start /d .. /b /wait cmd /c rd /s /q repo",
            ):
                with self.subTest(shell=shell, bad=bad):
                    self.assertFalse(self._check(bad, shell=shell)[0])
            for ok in ("start /b /wait cmd /c del build/out.txt", "start https://example.com"):
                with self.subTest(shell=shell, ok=ok):
                    self.assertTrue(self._check(ok, shell=shell)[0])


if __name__ == "__main__":
    unittest.main()
