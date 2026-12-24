"""
Written by: Claude Opus 5.6
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import tempfile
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
    ),
    "powershell": (
        "function f { Set-Location .. }; Set-Location build && f && Remove-Item *",
        "Set-Location build && iex 'Set-Location ..' && Remove-Item *",
        "Remove-Item ('.g'+'it')",
        "$d='.g'+'it'; Remove-Item $d",
        "$c = 'ri'; & $c .git",
        "if ($x -ne 0) { Remove-Item .git }",
        "if ($x -eq (Remove-Item .git)) { exit 1 }",
    ),
}
_ALLOW = {
    "bash": (
        "cd build && rm -rf *",
        "clean() { rm -rf build dist; }; clean",
        "while IFS= read -r line; do echo $line; done < a.txt; D=build; rm -rf $D",
        'gh pr create --body "explains rm -rf .git" && rm -rf build',
    ),
    "powershell": (
        "Set-Location build && Remove-Item *",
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

    def test_folder_or_value_that_can_still_change_is_not_certain(self) -> None:
        for expected, table in ((False, _STOP), (True, _ALLOW)):
            for shell, commands in table.items():
                for command in commands:
                    with self.subTest(shell=shell, command=command):
                        self.assertEqual(self._allowed(command, shell), expected)


if __name__ == "__main__":
    unittest.main()
