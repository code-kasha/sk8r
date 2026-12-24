"""
Written by: Claude Opus 5.6
Reviewed by: GPT-6.3 Astra, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/programs.md
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sk8r.core.programs import find_program, project_folder

_NAME = "sk8r-probe"


def _program(folder: Path, file_name: str = f"{_NAME}.exe" if os.name == "nt" else _NAME) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    program = folder / file_name
    program.write_bytes(b"")
    program.chmod(0o755)
    return program


class ProgramsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()

    def _find(self, *entries: Path | str, project: Path, suffixes: tuple[str, ...] | None = None) -> str | None:
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(map(str, entries))}):
            return find_program(_NAME, project=project, suffixes=suffixes)

    def test_first_program_outside_the_project_wins(self) -> None:
        project = self.base / "project"
        first, second = _program(self.base / "first"), _program(self.base / "second")
        _program(project / "bin")
        entries = (project / "bin", self.base / "missing", f'"{first.parent}"', second.parent)
        self.assertEqual(self._find(*entries, project=project), str(first))
        self.assertIsNone(self._find(project / "bin", project=project))
        self.assertIsNotNone(self._find(project / "bin", project=self.base / "other"))
        with mock.patch.dict(os.environ, {"PATH": str(self.base)}):
            for name in ("", f"first/{_NAME}", f"first\\{_NAME}"):
                self.assertIsNone(find_program(name, project=project))

    def test_the_outermost_repository_is_the_project(self) -> None:
        inner = self.base / "outer" / "inner"
        inner.mkdir(parents=True)
        self.assertEqual(project_folder(inner), inner)
        (inner / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        (self.base / "outer" / "sk8r.toml").write_text("", encoding="utf-8")
        self.assertEqual(project_folder(inner), inner)
        (self.base / "outer" / ".git").mkdir()
        self.assertEqual(project_folder(inner), self.base / "outer")
        program = _program(self.base / "outer" / "bin")
        self.assertIsNone(self._find(program.parent, project=inner))

    def test_a_home_folder_in_git_keeps_its_own_programs(self) -> None:
        program = _program(self.base / ".local" / "bin")
        (self.base / ".git").mkdir()
        work = self.base / "work"
        work.mkdir()
        with mock.patch("sk8r.core.programs.Path.home", return_value=self.base):
            self.assertIsNone(project_folder(self.base))
            self.assertEqual(project_folder(work), work)
            self.assertEqual(self._find(program.parent, project=work), str(program))

    @unittest.skipUnless(os.name == "nt", "Windows chooses programs by suffix")
    def test_windows_suffixes_and_missing_parents(self) -> None:
        project, tools = self.base / "project", self.base / "tools"
        project.mkdir()
        script, program = _program(tools, f"{_NAME}.cmd"), _program(self.base / "later")
        with mock.patch.dict(os.environ, {"PATHEXT": ".EXE;.CMD"}):
            self.assertEqual(self._find(tools, project=project), str(script))
        self.assertEqual(self._find(tools, program.parent, project=project, suffixes=(".exe",)), str(program))
        _program(project / "bin")
        through_missing = self.base / "missing" / ".." / "project" / "bin"
        self.assertIsNone(self._find(through_missing, project=project))


if __name__ == "__main__":
    unittest.main()
