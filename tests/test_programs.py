"""Program lookup never lets a project's own files stand in for a PATH program (T1)."""

import json
import os
import shlex
import stat
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from support import TempDirTestCase, init_repo, run_cli, write_config

from sk8r.config import load_config
from sk8r.doctor import profile_findings, resolve_program
from sk8r.launchers import shell_script
from sk8r.programs import program_name, python_install_hint, tool, which
from sk8r.start import build_plan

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


class PythonFallbackTests(TempDirTestCase):
    def repo(self) -> Path:
        root = init_repo(self.tmp / "repo")
        subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.com",
                "commit",
                "--allow-empty",
                "-qm",
                "fixture",
            ],
            check=True,
        )
        return root

    def git_only_path(self) -> Path:
        folder = self.tmp / "bin"
        folder.mkdir()
        git = which("git")
        self.assertIsNotNone(git)
        (folder / "git").symlink_to(git or "")
        return folder

    def test_linux_path_matrix(self):
        for names, expected in (
            (["python3"], "python3"),
            (["python"], "python"),
            (["python", "python3"], "python"),
            ([], None),
        ):
            with self.subTest(names=names):
                folder = self.tmp / ("-".join(names) or "empty")
                for name in names:
                    make_program(folder, name, self.tmp / "ran")
                with patch.dict(os.environ, PATH=str(folder)), patch("sys.platform", "linux"):
                    self.assertEqual(program_name(self.tmp, "python"), expected or "python")
                    found = resolve_program(self.tmp, self.tmp, "python")
                    self.assertEqual(found, Path(which(expected) or "").resolve() if expected else None)
                    self.assertEqual(program_name(self.tmp, "./python"), "./python")
                    self.assertEqual(program_name(self.tmp, "{venv_python}"), str(self.tmp / ".venv/bin/python"))

    def test_windows_keeps_python_and_py(self):
        folder = self.tmp / "bin"
        make_program(folder, "python3", self.tmp / "ran")
        make_program(folder, "py", self.tmp / "ran")
        with patch.dict(os.environ, PATH=str(folder)), patch("sys.platform", "win32"):
            self.assertEqual(program_name(self.tmp, "python"), "python")
            self.assertIsNone(resolve_program(self.tmp, self.tmp, "python"))
            self.assertIsNotNone(resolve_program(self.tmp, self.tmp, "py"))
            self.assertIsNone(python_install_hint("python"))

    @unittest.skipUnless(sys.platform == "linux", "requires Linux PATH executables")
    def test_run_preview_t3_action_and_launcher(self):
        root = self.repo()
        (root / "index.html").touch()
        folder = self.git_only_path()
        marker = self.tmp / "ran"
        python = make_program(folder, "python3", marker)
        args = ("--project", str(root))
        with patch.dict(os.environ, PATH=str(folder)):
            code, out, err = run_cli("run", "--dry-run", "--t3", "off", "--set", "port=8765", "--json", *args)
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            verify = [action for action in data["plan"] if action["action"] == "verify"]
            self.assertEqual(len(verify), 1, err)
            self.assertEqual(verify[0]["commands"][0][:3], ["python3", "-m", "http.server"])
            _, out, _ = run_cli("run", "--dry-run", "--t3", "off", "--set", "port=8765", *args)
            self.assertIn('["python3", "-m", "http.server"', out)
            self.assertFalse(marker.exists())
            code, _, err = run_cli("run", "--yes", "--no-verify", "--t3", "off", "--set", "port=8765", *args)
            self.assertEqual(code, 0, err)
            self.assertEqual(load_config(root).run["serve"].tabs[0].commands[0][0], "python")
            tab = build_plan(load_config(root), "serve", "lan").tabs[0]
            self.assertTrue(shell_script(tab).startswith(shlex.quote(str(python.resolve())) + " -m http.server"))
            _, action_out, _ = run_cli("run", "--dry-run", "--t3", "off", "--json", *args)
            script = next(s["command"] for s in json.loads(action_out)["scripts"] if s["name"] == "server")
            code, out, err = run_cli(*shlex.split(script)[1:], *args)
            self.assertEqual(code, 0, err)
            self.assertIn('["python3", "-m", "http.server"', out)
            self.assertTrue(marker.exists())

    @unittest.skipUnless(sys.platform == "linux", "requires Linux PATH executables")
    def test_setup_bootstrap_and_missing_python_diagnostics(self):
        root = self.repo()
        backend = root / "backend"
        backend.mkdir()
        write_config(
            root,
            'schema_version=1\n[project]\nname="fallback"\n[run.dev]\n'
            'tabs=[{title="app", dir="backend", commands=[["{venv_python}", "-V"]]}, '
            f'{{title="other", commands=[[{json.dumps(sys.executable)}, "-V"]]}}]\n'
            'setup=[{description="Create venv", dir="backend", commands=[["python", "-m", "venv", ".venv"]]}]\n'
            '[run.plain]\ntabs=[{title="app", commands=[["python", "-V"]]}]\n',
        )
        folder = self.git_only_path()
        args = ("--project", str(root))
        with patch.dict(os.environ, PATH=str(folder)):
            with patch("sk8r.programs.platform.freedesktop_os_release", return_value={"ID_LIKE": "ubuntu debian"}):
                code, out, _ = run_cli("doctor", *args)
                self.assertEqual(code, 1)
                self.assertIn("tab 'app': neither `python` nor `python3`", out)
                self.assertIn("setup 'Create venv': neither `python` nor `python3`", out)
                self.assertIn("sudo apt install python3", out)
                self.assertIn("python-is-python3", out)
                code, out, err = run_cli("start", "dev", "--tab", "other", "--dry-run", *args)
                self.assertEqual(code, 0, out + err)
                code, _, err = run_cli("run", "--dry-run", "--json", "--t3", "off", *args)
                self.assertEqual(code, 0)
                self.assertIn("sudo apt install python3", err)
            with patch("sk8r.programs.platform.freedesktop_os_release", return_value={"ID": "fedora"}):
                code, out, _ = run_cli("start", "plain", "--no-check", "--dry-run", *args)
                self.assertEqual(code, 0)
                self.assertIn("neither `python` nor `python3`", out)
                self.assertIn("your system package manager", out)
            marker = self.tmp / "bootstrap-ran"
            bootstrap = make_program(folder, "python3", marker)
            venv = make_program(backend / ".venv/bin", "python", self.tmp / "venv-ran")
            code, out, err = run_cli("run", "--dry-run", "--json", "--t3", "off", *args)
            self.assertEqual(code, 0, err)
            setup = next(action for action in json.loads(out)["plan"] if action["action"] == "setup")
            self.assertEqual(setup["commands"], [["python3", "-m", "venv", ".venv"]])
            code, out, err = run_cli("setup", "dev", "--dry-run", *args)
            self.assertEqual(code, 0, err)
            self.assertIn('["python3", "-m", "venv", ".venv"]', out)
            self.assertIn(str(bootstrap.resolve()), out)
            self.assertFalse(marker.exists())
            code, out, err = run_cli("setup", "dev", "--yes", *args)
            self.assertEqual(code, 0, out + err)
            self.assertTrue(marker.exists())
            config = load_config(root)
            self.assertEqual(build_plan(config, "dev").tabs[0].commands[0][0], str(venv))
            self.assertFalse(any(f.code == "program-missing" for f in profile_findings(config, "dev")))
