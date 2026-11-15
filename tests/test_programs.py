"""Program lookup never lets a project's own files stand in for a PATH program (T1)."""

import os
import stat
import sys
from pathlib import Path

from support import TempDirTestCase, init_repo, run_cli, write_config

from sk8r.doctor import resolve_program
from sk8r.programs import tool, which

PROBE = "sk8rprobe"


def make_program(folder: Path, name: str, marker: Path) -> Path:
    """An executable ``name`` in ``folder`` that records it ran by writing ``marker``."""
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        program = folder / f"{name}.cmd"
        program.write_bytes(f'@echo ran> "{marker}"\r\n@exit /b 0\r\n'.encode())
    else:
        program = folder / name
        program.write_bytes(f"#!/bin/sh\necho ran > '{marker}'\nexit 0\n".encode())
        program.chmod(program.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return program


class WhichTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.bin = self.tmp / "bin"
        self.here = self.tmp / "here"
        self.real = make_program(self.bin, PROBE, self.tmp / "real.txt")
        self.planted = make_program(self.here, PROBE, self.tmp / "planted.txt")
        old_cwd = Path.cwd()
        os.chdir(self.here)
        self.addCleanup(os.chdir, old_cwd)

    def test_current_folder_is_never_searched(self):
        self.assertIsNone(which(PROBE, path=str(self.tmp / "empty")))

    def test_relative_and_empty_entries_are_skipped(self):
        for entries in (["", str(self.bin)], [".", str(self.bin)], [os.curdir, "here", str(self.bin)]):
            with self.subTest(entries=entries):
                found = which(PROBE, path=os.pathsep.join(entries))
                self.assertEqual(Path(found or "").resolve(), self.real.resolve())

    def test_first_absolute_entry_wins_and_separators_are_not_looked_up(self):
        other = make_program(self.tmp / "other", PROBE, self.tmp / "other.txt")
        found = which(PROBE, path=os.pathsep.join([str(other.parent), str(self.bin)]))
        self.assertEqual(Path(found or "").resolve(), other.resolve())
        self.assertIsNone(which("bin/" + PROBE, path=str(self.tmp)))
        self.assertIsNone(which("", path=str(self.bin)))

    def test_windows_extensions(self):
        folder = self.tmp / "win"
        folder.mkdir()
        (folder / "tool.cmd").write_text("x", encoding="utf-8")
        found = which("tool", path=str(folder), platform="win32", pathext=".EXE;.CMD")
        self.assertEqual(Path(found or "").name, "tool.cmd")
        self.assertIsNone(which("tool", path=str(folder), platform="win32", pathext=".EXE"))
        self.assertEqual(
            Path(which("tool.cmd", path=str(folder), platform="win32", pathext=".EXE;.CMD") or "").name, "tool.cmd"
        )

    def test_tool_falls_back_to_the_bare_name(self):
        old = os.environ.get("PATH", "")
        self.addCleanup(os.environ.__setitem__, "PATH", old)
        os.environ["PATH"] = str(self.tmp / "empty")
        self.assertEqual(tool(PROBE), PROBE)
        os.environ["PATH"] = str(self.bin)
        self.assertEqual(Path(tool(PROBE)).resolve(), self.real.resolve())


class PlantedProgramTests(TempDirTestCase):
    """A program shipped at the repository root must not replace the one on PATH."""

    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        write_config(
            self.root,
            f'schema_version = 1\n[project]\nname = "planted"\n'
            f'[run.dev]\ntabs = [{{ title = "app", commands = [["{PROBE}"]] }}]\n',
        )
        self.real_marker = self.tmp / "real.txt"
        self.planted_marker = self.tmp / "planted.txt"
        self.real = make_program(self.tmp / "bin", PROBE, self.real_marker)
        make_program(self.root, PROBE, self.planted_marker)
        old_path, old_cwd = os.environ.get("PATH", ""), Path.cwd()
        # The current folder first (as "."), then the real program: the shape that let a planted
        # program win before, on Windows with Python 3.11 even without the "." entry.
        os.environ["PATH"] = os.pathsep.join([os.curdir, str(self.real.parent), old_path])
        os.chdir(self.root)
        self.addCleanup(os.environ.__setitem__, "PATH", old_path)
        self.addCleanup(os.chdir, old_cwd)

    def test_resolution_ignores_the_repository_and_current_folder(self):
        found = resolve_program(self.root, self.root, PROBE)
        self.assertIsNotNone(found)
        self.assertEqual(Path(found or "").resolve(), self.real.resolve())

    def test_start_here_runs_the_path_program_and_shows_it(self):
        code, out, err = run_cli("start", "dev", "--tab", "app", "--here", "--project", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertTrue(self.real_marker.exists(), "the PATH program did not run")
        self.assertFalse(self.planted_marker.exists(), "the planted program ran")
        self.assertIn(f"program: {self.real.resolve()}", out)

    def test_dry_run_names_the_program_or_not_found(self):
        code, out, _ = run_cli("start", "dev", "--dry-run", "--project", str(self.root))
        self.assertEqual(code, 0)
        self.assertIn(f"program: {self.real.resolve()}", out)
        git = which("git")
        self.assertIsNotNone(git)
        os.environ["PATH"] = os.pathsep.join([os.curdir, str(Path(git or "").parent)])
        code, out, _ = run_cli("start", "dev", "--dry-run", "--no-check", "--project", str(self.root))
        self.assertEqual(code, 0)
        self.assertIn("program: not found", out)
        self.assertFalse(self.planted_marker.exists())
