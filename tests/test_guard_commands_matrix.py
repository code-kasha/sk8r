"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6, GPT-6.3 Astra, GPT-6.2 Sol, DeepSeek V4.1 Flash
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import tempfile
import time
import unittest
from collections.abc import Iterator
from itertools import product
from pathlib import Path

from sk8r.guard.commands import check_command
from sk8r.trucks.shared.protected_files import GUARD_FILES, is_guard_path

_NAMING = {
    "bash": (
        "{run:TARGET}",
        "t=TARGET; {run:$t}",
        "t=build; if a; then t=TARGET; fi; {run:${t}}",
        "for t in build TARGET; do {run:$t}; done",
        "{run:${unset_name:-TARGET}}",
        "t=build; t=TARGET; {run:$t}",
    ),
    "powershell": (
        "{run:TARGET}",
        "$t = 'TARGET'; {run:$t}",
        "$env:t = 'build'; if ($a) { $env:t = 'TARGET' }; {run:$env:t}",
        "foreach ($t in 'build', 'TARGET')\n{\n  {run:$t}\n}",
    ),
}
_DELETES = {
    "bash": ("rm -rf {}", "sudo rm -r {}", "mv {} old", "find {} -delete"),
    "powershell": ("Remove-Item {} -Recurse", "Move-Item {} old", "Rename-Item {} old"),
}
_RUNS = {
    "bash": (
        "{}",
        'bash -c "{}"',
        'bash -c -- "{}"',
        'bash -eu -o pipefail -c "{}"',
        'env -S "{}"',
        'find src -exec sh -c "{}" \\;',
        "x=$( {} )",
        'trap "{}" EXIT',
        "timeout 5 {}",
    ),
    "powershell": ("{}", 'pwsh -c "{}"', "try {{ {} }} catch {{ }}"),
}
_PROTECTED = {
    "bash": (".git", "../proj", "../group", "sk8r.toml", "~", "$HOME", "$PWD"),
    "powershell": (".git", "../proj", "../group", "sk8r.toml", "~"),
}


def _commands(shell: str, target: str) -> Iterator[str]:
    for naming, delete, run in product(_NAMING[shell], _DELETES[shell], _RUNS[shell]):
        start = naming.index("{run:")
        end = naming.index("}", start) + (1 if naming[start + 5 : start + 7] == "${" else 0)
        reference = naming[start + 5 : end]
        text = naming[:start] + run.format(delete.format(reference)) + naming[end + 1 :]
        yield text.replace("TARGET", target)


class GuardCommandsMatrixTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "work" / "proj"
        for name in (".git", "build", "dist", "src"):
            (self.root / name).mkdir(parents=True)
        (self.root / "sk8r.toml").write_text("[agents]\n", encoding="utf-8")
        other = self.root.parent / "group" / "deep" / "other"
        other.mkdir(parents=True)
        (other / "sk8r.toml").write_text("[agents]\n", encoding="utf-8")

    def _allowed(self, command: str, shell: str) -> bool:
        return check_command(command, shell=shell, cwd=self.root, project_root=self.root).allowed

    def test_every_way_to_name_and_run_a_protected_target_is_stopped(self) -> None:
        for shell, targets in _PROTECTED.items():
            for target in targets:
                through = [text for text in _commands(shell, target) if self._allowed(text, shell)]
                with self.subTest(shell=shell, target=target):
                    self.assertEqual(through, [])

    def test_the_same_commands_go_ahead_for_a_build_folder(self) -> None:
        for shell in _PROTECTED:
            stopped = [text for text in _commands(shell, "dist") if not self._allowed(text, shell)]
            with self.subTest(shell=shell):
                self.assertEqual(stopped, [])

    def test_powershell_char_traits_whitespace_quotes_dashes_and_escapes(self) -> None:
        denied = [
            "rm\x00sk8r.toml",
            "rm\x0bsk8r.toml",
            "rm\x0csk8r.toml",
            "rm\x85sk8r.toml",
            "rm\xa0sk8r.toml",
            "rm\u1680sk8r.toml",
            "rm\u2000sk8r.toml",
            "rm\u200ask8r.toml",
            "rm\u2028sk8r.toml",
            "rm\u2029sk8r.toml",
            "rm\u202fsk8r.toml",
            "rm\u205fsk8r.toml",
            "rm\u3000sk8r.toml",
            "echo hi\rrm sk8r.toml",
            "# comment\rrm sk8r.toml",
            "rm<#hi#>sk8r.toml",
            "Remove-Item \u2018sk8r.toml\u2019",
            "Remove-Item \u2018sk8r.toml'",
            "Remove-Item '\u2018sk8r.toml\u201b",
            "Remove-Item \u201csk8r.toml\u201d",
            'Remove-Item \u201csk8r.toml"',
            'Remove-Item "sk8r.toml\u201e',
            "Remove-Item \u2013Path:sk8r.toml",
            "Move-Item dist \u2014Destination:sk8r.toml",
            "pwsh \u2015EncodedCommand ZABlAGwA",
            "rm `u{73}k8r.toml",
            'rm "`u{2e}git"',
            "Write-Output $( <# ) #> rm sk8r.toml )",
            "iex @\u2018\nrm sk8r.toml\n\u2019@",
            "iex @'\rrm sk8r.toml\r'@",
        ]
        for cmd in denied:
            with self.subTest(cmd=cmd):
                self.assertFalse(self._allowed(cmd, "powershell"), f"Allowed PowerShell bypass: {cmd!r}")
        for ok in (
            "Remove-Item \u2018dist\u2019",
            "Remove-Item\u00a0\u2013Path:dist",
            "Write-Output \u201chello\u201d",
            'rg "rm -rf" src',
            'grep "rm -rf" src',
            'egrep "rm -rf" src',
            'fgrep "rm -rf" src',
            'ag "rm -rf" src',
            'ack "rm -rf" src',
        ):
            with self.subTest(ok=ok):
                self.assertTrue(self._allowed(ok, "powershell"), f"Denied harmless PowerShell command: {ok!r}")

    def test_cmd_caret_switches_variables_separators_and_prefixes(self) -> None:
        cmd_denied = [
            "d^el sk8r.toml",
            "del^ sk8r.toml",
            "del^,sk8r.toml",
            "del^;sk8r.toml",
            "del^=sk8r.toml",
            "del^/q sk8r.toml",
            "del^\n sk8r.toml",
            "echo hi^\n&& del sk8r.toml",
            'echo "a"^"b && del sk8r.toml',
            'echo ^"a^" && del sk8r.toml',
            'echo "a^" && del sk8r.toml',
            "r^d /s /q .git",
            "del/q sk8r.toml",
            "del/f/q sk8r.toml",
            'del/q"sk8r.toml"',
            "rd/s/q .git",
            "@del sk8r.toml",
            "@@rd /s /q .git",
            "(del sk8r.toml)",
            "@(del sk8r.toml)",
            "echo ok & del sk8r.toml",
            "del,sk8r.toml",
            "del;sk8r.toml",
            "del=sk8r.toml",
            ";del sk8r.toml",
            ",del sk8r.toml",
            "=del sk8r.toml",
            "@;del sk8r.toml",
            ";@del sk8r.toml",
            "(;del sk8r.toml)",
            "2>nul del,sk8r.toml",
            "2>nul;del sk8r.toml",
            "2>&1;del,sk8r.toml",
            "2>a^ b del,sk8r.toml",
            "2>a^;b del,sk8r.toml",
            "2>a^,b del,sk8r.toml",
            "2>a^=b del,sk8r.toml",
            "2>nul cd .. && rd /s /q proj",
            "echo ok && 2>nul del sk8r.toml",
            "for %i in (1) do del,sk8r.toml",
            "for %i in (1) do;del,sk8r.toml",
            "for %i in (1) do 2>nul del,sk8r.toml",
            "if 1==1 (echo a) else del,sk8r.toml",
            "if 1==1 (echo a) else;del,sk8r.toml",
            "if 1==1 (echo a) else 2>nul del,sk8r.toml",
            ";if 1==1 del,sk8r.toml",
            "if (1)==(1) ;del,sk8r.toml",
            '"del",sk8r.toml',
            "del. sk8r.toml",
            "del+ sk8r.toml",
            "del: sk8r.toml",
            "del[ sk8r.toml",
            "del %TARGET%",
            "del %CD%\\sk8r.toml",
            "rd /s /q %TEMP%",
            "rd /s /q %TMP%",
            "set TEMP=x & del /q %TEMP%\\foo",
            "rd /s /q %USERPROFILE%",
            "%CMD% sk8r.toml",
            "del !TARGET!",
            "call del sk8r.toml",
            "if exist sk8r.toml del sk8r.toml",
            "if 1==1 (del sk8r.toml)",
            "for %f in (sk8r.toml) do del %f",
            "move/y sk8r.toml backup.toml",
            "ren,AGENTS.md,backup.md",
        ]
        for body in cmd_denied:
            with self.subTest(shell="cmd", cmd=body):
                self.assertFalse(self._allowed(body, "cmd"), f"Allowed cmd bypass: {body!r}")
        for outer_shell, wrapped in (
            ("powershell", "cmd /c d^el sk8r.toml"),
            ("powershell", 'cmd /c "r^d /s /q .git"'),
            ("powershell", "cmd /c del/q sk8r.toml"),
            ("powershell", 'cmd /c "@(del,sk8r.toml)"'),
            ("powershell", 'cmd /c "echo ok & del %X%"'),
            ("powershell", 'cmd /c ";del sk8r.toml"'),
            ("powershell", 'cmd /c "2>nul del,sk8r.toml"'),
            ("powershell", 'cmd /c "for %i in (1) do del,sk8r.toml"'),
            ("powershell", 'cmd /c "2>nul cd .. && rd /s /q proj"'),
            ("powershell", 'cmd /c "2>a^ b del,sk8r.toml"'),
            ("powershell", 'cmd /c "rd /s /q $x"'),
            ("powershell", 'cmd /c "rd /s /q $(foo)"'),
            ("bash", 'cmd /c "r^d /s /q .git"'),
            ("bash", 'cmd /c "rd /s /q $x"'),
            ("cmd", 'cmd /c "del %X%"'),
            ("bash", "cmd /c del/q sk8r.toml"),
        ):
            with self.subTest(shell=outer_shell, cmd=wrapped):
                self.assertFalse(self._allowed(wrapped, outer_shell), f"Allowed wrapped cmd bypass: {wrapped!r}")
        for ok in (
            "git status",
            "echo %PATH%",
            "del/q dist",
            "2>nul del dist",
            "2>nul",
            "echo ok && 2>nul del dist",
            "rd /s /q dist",
            "if exist dist del dist",
            "del /q %TEMP%\\sk8r_temp_junk_file",
            "del /q %TMP%\\sk8r_temp_junk_file",
            'echo "a"^"b" && del sk8r.toml',
        ):
            with self.subTest(ok=ok):
                self.assertTrue(self._allowed(ok, "cmd"), f"Denied harmless cmd command: {ok!r}")
        self.assertTrue(self._allowed("cmd /c del /q %TEMP%\\sk8r_temp_junk_file", "powershell"))
        self.assertFalse(self._allowed('echo "a"^"b" && del sk8r.toml', "powershell"))
        for padded in ("2>nul " * 1000 + "," * 2500, "echo " + "a " * 3900 + "," * 20000):
            start = time.perf_counter()
            self._allowed(padded, "cmd")
            self.assertLess(time.perf_counter() - start, 15.0)

    def test_bash_locale_quotes_ansi_c_unicode_width_and_subshell_escapes(self) -> None:
        denied = [
            'rm $"sk8r.toml"',
            '$"rm" $"sk8r.toml"',
            'rm $"$(echo .git)"',
            "rm $'\\u002egit'",
            "rm $'\\u002ecodex/hooks.json'",
            "rm $'\\u002eclaude/settings.json'",
            "rm $'\\u002eagents/plugins/sk8r/hooks.json'",
            "rm $'\\U00000073k8r.toml'",
            "echo $(echo $'\\')'; rm sk8r.toml)",
            "rm $'\\x73k8r.toml'",
        ]
        for cmd in denied:
            with self.subTest(cmd=cmd):
                decision = check_command(
                    cmd,
                    shell="bash",
                    cwd=self.root,
                    project_root=self.root,
                    protected_files=GUARD_FILES,
                    is_guard_path=is_guard_path,
                )
                self.assertFalse(decision.allowed, f"Allowed Bash bypass: {cmd!r}")
        for ok in ('rm $"dist"', "echo $'\\u002ecodex'", "echo $(echo $'\\')')"):
            with self.subTest(ok=ok):
                self.assertTrue(self._allowed(ok, "bash"), f"Denied harmless Bash command: {ok!r}")


if __name__ == "__main__":
    unittest.main()
