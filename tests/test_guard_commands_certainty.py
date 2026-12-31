"""
Written by: Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-31
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from sk8r.guard.commands import check_command

_STOP = {
    "bash": (
        "f() { cd ..; }; cd build && f && rm -rf *",
        "function f { cd ..; }; cd build && f && rm -rf *",
        "f() { cd ..; }; (cd build && f && rm -rf *)",
        "cd build && eval 'cd ..' && rm -rf *",
        "IFS=:; D=build:.git; rm -rf $D",
        "CDPATH=..; cd proj && rm -rf *",
        "export CDPATH=..; cd proj && rm -rf *",
        "true || cd build && rm -rf *",
        "true ||\ncd build && rm -rf .git",
        "echo x | cd build && rm -rf *",
        "! cd build && rm -rf *",
        "D=build; [ -f a.txt ] && D=.; cd $D && rm -rf *",
        "pushd .. && pushd /tmp && pushd && rm -rf proj",
        "((rm -rf .git) )",
        "((cd ..; rm -rf proj) )",
        "echo $((rm -rf .git) )",
        "find . -name '*.pyc' -execdir rm -rf ../.git \\;",
        "find . -name '*.pyc' -exec env -C .. rm -rf proj \\;",
        "find . -name '*.pyc' -exec python -c \"os.system('rm -rf .git')\" \\;",
        "find . -name x -prune -delete",
        'cmd /c "if exist .git rd /s /q .git"',
        'cmd /c "call rd /s /q .git"',
        'cmd /c"rd /s /q .git"',
        "D=build; command eval 'D=.git'; rm -rf \"$D\"",
        "D=build; builtin read -r D <<< .git; rm -rf \"$D\"",
        'D=build; N=D; eval "$N=.git"; rm -rf "$D"',
        'D=build; N=D; printf -v "$N" .git; rm -rf "$D"',
        'D=build; declare -n R=D; R=.git; rm -rf "$D"',
        'select D in build .git; do rm -rf "$D"; done',
        "c='cd ..'; eval \"$c\"; rm -rf proj",
        "rm -rf .[^x]*",
        "rm -rf ~+/.git",
        "$(which rm) -rf .git",
        "sudo $(which rm) -rf .git",
        "rm -rf ~0/.git",
        '[ -d dist ] && D=dist; rm -rf "$D"/*',
        'if [ -d dist ]; then D=dist; fi; rm -rf "$D"/*',
        '[ -d build ] && D=build; cd "$D" && rm -rf *',
        'D=build true; cd "$D" && rm -rf *',
        "find . -name '*.pyc' -exec mv --target-directory=.git/refs {} +",
    ),
    "powershell": (
        "function f { Set-Location .. }; Set-Location build && f && Remove-Item *",
        "Set-Location build && iex 'Set-Location ..' && Remove-Item *",
        "Remove-Item ('.g'+'it')",
        "$d='.g'+'it'; Remove-Item $d",
        "$c = 'ri'; & $c .git",
        "if ($x -ne 0) { Remove-Item .git }",
        "if ($x -eq (Remove-Item .git)) { exit 1 }",
        "$true || Set-Location build && Remove-Item *",
        '$d="build"; $d="."; cd $d && ri * -r -fo',
        "$d = 'build'; Set-Variable -Value '.git' -Name d; Remove-Item $d",
        "$d = 'build'; $global:d = '.git'; Remove-Item $d",
        "$d = 'build'; $x = $d = '.git'; Remove-Item $d",
        "$d = 'build'; $d, $e = '.git', 'x'; Remove-Item $d",
        "$d = 'build'; &('iex') \"`$d = '.git'\"; Remove-Item $d",
        "pwsh -en AAAA",
        "if ($x) { $d = 'dist' }; Remove-Item \"$d/*\" -Recurse",
        "foreach ($d in @('build', '.git')) { Remove-Item $d }",
    ),
}
_ALLOW = {
    "bash": (
        "cd build && rm -rf *",
        "clean() { rm -rf build dist; }; clean",
        "while IFS= read -r line; do echo $line; done < a.txt; D=build; rm -rf $D",
        "cd build &&\nrm -rf *",
        'D=dist; rm -rf "$D"/*',
        'D=dist; if [ -d "$D" ]; then rm -rf "$D"/*; fi',
        'if [ -n "$CI" ]; then D=dist; else D=build; fi; rm -rf "$D"',
        'D=dist; read -r major minor <<< "$version"; rm -rf "$D"',
        "export -n FOO; D=dist; rm -rf $D",
        "find . -name '*.log' -execdir mv {} {}.old \\;",
        "if true; then cd build && rm -rf *; fi",
        "make && cd build && rm -rf *",
        "D=build; cd $D && rm -rf *",
        "(( n = (1 + 2) * 3 )); rm -rf build",
        "find . -path ./build -prune -o -name '*.pyc' -delete",
        "trap \"rm -f $TMPDIR/x\" EXIT; rm -rf build",
        'cmd /c "if exist build echo yes"',
        'gh pr create --body "explains rm -rf .git" && rm -rf build',
    ),
    "powershell": (
        "Set-Location build && Remove-Item *",
        "foreach ($d in @('build', 'dist')) { Remove-Item $d -Recurse -Force }",
        '$d = "build"; $q = "$k=$v"; $line = "====="; Remove-Item $d',
        "npm run build; if ($LASTEXITCODE -ne 0) { exit 1 }; Remove-Item dist -Recurse",
        "if ($env:CI -eq 'true' -and $n -gt 1) { Remove-Item build }",
    ),
}


class GuardCommandsCertaintyTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "proj"
        for name in (".git/objects", "build", "dist"):
            (self.root / name).mkdir(parents=True)
        (self.root / "sk8r.toml").write_text('[agents]\nlead = "a"\n', encoding="utf-8")

    def _allowed(self, command: str, shell: str) -> bool:
        return check_command(command, shell=shell, cwd=self.root, project_root=self.root).allowed

    def test_powershell_status_is_only_a_boolean_in_a_condition(self) -> None:
        for command in (
            "npm test; if ($?) { npm run build }",
            'sk8r log append "a"; if ($?) { sk8r pulse set --clear-next }',
            "if(!$?){ Write-Host failed } elseif ( $? ) { git status } else { exit 1 }",
            "$uv = (Get-Command uv).Source; if ($?) { & $uv --version }",
        ):
            self.assertTrue(self._allowed(command, "powershell"), command)
        for command in (
            "npm test; if ($?) { Remove-Item sk8r.toml }",
            "if ($?) { Remove-Item -Recurse -Force .git }",
            "if (!$?) { git status } else { Remove-Item AGENTS.md }",
            "if ($?) { git status } elseif (!$?) { Remove-Item .git }",
        ):
            decision = check_command(command, shell="powershell", cwd=self.root, project_root=self.root)
            self.assertEqual(decision.code, "protected_command_target", command)
        for command in (
            '$c = "rm"; & $c sk8r.toml',
            '$c = "Remove-Item"; if ($?) { & $c sk8r.toml }',
            "if ($(rm sk8r.toml)) { git status }",
            "if ($?) { git status } else { iex $? }", "if ($!) { git status }",
            "iex $?", "Remove-Item $?", "Remove-Item ($?)",
        ):
            self.assertFalse(self._allowed(command, "powershell"), command)

    def test_folder_or_value_that_can_still_change_is_not_certain(self) -> None:
        for expected, table in ((False, _STOP), (True, _ALLOW)):
            for shell, commands in table.items():
                for command in commands:
                    with self.subTest(shell=shell, command=command):
                        self.assertEqual(self._allowed(command, shell), expected)

    def test_long_values_and_digits_stay_fast(self) -> None:
        chain = "; ".join(f"A{i}=$A{i + 1}$A{i + 1}" for i in range(400)) + "; A400=xx; rm -rf $A0"
        digits = "rm " + " ".join(["1" * 16_000] * 20)
        for command in (chain, digits):
            started = time.perf_counter()
            check_command(command, shell="bash", cwd=self.root, project_root=self.root)
            self.assertLess(time.perf_counter() - started, 15.0)

    def test_messages_say_how_to_rewrite_the_command(self) -> None:
        cases = (
            ("find . -name '*.snap' -delete", "Name the folder"),
            ("npm rm left-pad", "as its own command"),
        )
        for command, advice in cases:
            with self.subTest(command=command):
                decision = check_command(command, shell="bash", cwd=self.root, project_root=self.root)
                self.assertFalse(decision.allowed)
                self.assertIn(advice, decision.next_step or "")


if __name__ == "__main__":
    unittest.main()
