"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import tempfile
import unittest
from collections.abc import Iterator
from itertools import product
from pathlib import Path

from sk8r.guard.commands import check_command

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


if __name__ == "__main__":
    unittest.main()
