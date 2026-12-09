import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import call, patch

from support import TempDirTestCase, init_repo, run_cli, symlink_or_skip

from sk8r.config import ConfigError, load_config
from sk8r.doctor import Report, path_program_resolved, profile_findings, resolve_program


class SetupTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        (self.root / "work").mkdir()
        self.target = self.root / "sk8r.toml"
        self.write()

    def write(self, commands=None, extra="", directory="work"):
        if commands is None:
            commands = [[sys.executable, "-c", "from pathlib import Path; Path('marker').write_text('ok')"]]
        self.target.write_text(
            'schema_version = 1\n[project]\nname = "test"\n'
            '[[run.dev.tabs]]\ntitle = "app"\ncommands = [["git", "--version"]]\n'
            '[[run.dev.setup]]\ndescription = "dependencies"\n'
            f"dir = {json.dumps(directory)}\ncommands = {json.dumps(commands)}\n"
            'ready = ["work/marker"]\n' + extra,
            encoding="utf-8",
        )

    def cli(self, *args):
        return run_cli("setup", "dev", "--project", str(self.root), *args)

    def test_config_and_summary(self):
        entry = load_config(self.root).run["dev"].setup[0]
        self.assertEqual(str(entry.dir), "work")
        self.assertEqual(str(entry.ready[0]), "work/marker")
        code, out, _ = run_cli("config", "check", "--project", str(self.root))
        self.assertEqual(code, 0)
        self.assertIn("setup: dependencies", out)
        self.assertIn("command:", out)
        self.assertIn("work/marker", out)

    def test_setup_preview_notes_only_recognized_current_user_module_installs(self):
        commands = [
            ["pwsh", "-NoProfile", "-Command", "Install-PSResource", "-Scope", "CurrentUser", "-Name", "Pester"],
            ["pwsh", "-ExecutionPolicy", "Bypass", "-c", "Install-Module -Scope:'CurrentUser' -Name Pester"],
            ["pwsh", "-Command", "Install-PSResource -Scope AllUsers -Name Pester"],
            ["pwsh", "-File", "app.ps1", "-Command", "Install-PSResource -Scope CurrentUser"],
            ["pwsh", "-Command", "Write-Output 'Install-PSResource -Scope CurrentUser'"],
        ]
        self.write(commands)
        code, out, err = self.cli("--dry-run")
        self.assertEqual((code, err), (0, ""))
        note = "    Installs PowerShell modules for your user account. sk8r undo leaves them installed."
        self.assertEqual(out.splitlines().count(note), 2)
        for command in commands[:2]:
            self.assertIn(f"  command: {json.dumps(command)}\n{note}\n", out)
        self.assertIn("Dry run: nothing executed.", out)

    def test_invalid_config(self):
        for extra in ("typo = true\n", 'ready = ["../escape"]\n'):
            self.write(extra=extra if extra.startswith("typo") else "")
            if extra.startswith("ready"):
                self.target.write_text(
                    self.target.read_text(encoding="utf-8").replace('ready = ["work/marker"]', extra), encoding="utf-8"
                )
            with self.assertRaises(ConfigError):
                load_config(self.root)
        for directory in ("../escape", "/absolute", "C:/absolute"):
            self.write(directory=directory)
            with self.assertRaises(ConfigError):
                load_config(self.root)

    def test_invalid_types_and_commands(self):
        original = self.target.read_text(encoding="utf-8")
        for old, new in (
            ('description = "dependencies"', "description = 1"),
            ('description = "dependencies"', 'description = ""'),
            ('ready = ["work/marker"]', 'ready = "work/marker"'),
            ('ready = ["work/marker"]', "ready = [false]"),
            ("[[run.dev.setup]]", "[run.dev.setup]"),
        ):
            self.target.write_text(original.replace(old, new), encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(self.root)
        for commands in ([], ["shell string"], [[""]], [["python", 1]]):
            self.write(commands=commands)
            with self.assertRaises(ConfigError):
                load_config(self.root)

    def test_symlink_escape(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        symlink_or_skip(self, self.root / "link", outside)
        self.write(directory="link")
        with self.assertRaises(ConfigError):
            load_config(self.root)
        self.write()
        self.target.write_text(
            self.target.read_text(encoding="utf-8").replace('"work/marker"', '"link/marker"'), encoding="utf-8"
        )
        with self.assertRaises(ConfigError):
            load_config(self.root)

    def test_defaults_and_no_entries(self):
        text = self.target.read_text(encoding="utf-8")
        self.target.write_text(
            text.replace('dir = "work"\n', "").replace('ready = ["work/marker"]\n', ""), encoding="utf-8"
        )
        entry = load_config(self.root).run["dev"].setup[0]
        self.assertEqual(str(entry.dir), ".")
        self.assertEqual(entry.ready, ())
        self.target.write_text(text.split("[[run.dev.setup]]")[0], encoding="utf-8")
        code, out, _ = self.cli()
        self.assertEqual(code, 0)
        self.assertIn("no setup entries", out)

    def test_dry_run_and_noninteractive_refusal(self):
        with patch("sk8r.setup.sys.stdin.isatty", return_value=False), patch("sk8r.setup.subprocess") as processes:
            self.assertEqual(self.cli("--dry-run")[0], 0)
            code, out, err = self.cli()
            self.assertEqual(code, 1)
            self.assertIn("confirmation required", err)
            self.assertIn("folder:", out)
            processes.processes.run.assert_not_called()

    def test_interactive_yes_no(self):
        for answer, expected in (("no", 1), ("YES", 0)):
            with patch("sk8r.setup.sys.stdin.isatty", return_value=True), patch("builtins.input", return_value=answer):
                self.assertEqual(self.cli()[0], expected)
            self.assertEqual((self.root / "work/marker").exists(), expected == 0)

    def test_yes_working_directory_and_doctor(self):
        code, out, err = self.cli("--yes")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((self.root / "work/marker").read_text(encoding="utf-8"), "ok")
        self.assertIn("profile-ready", out)
        self.assertNotIn("setup-needed", out)

    def test_order_and_stop_across_entries(self):
        def command(code):
            return [sys.executable, "-c", code]

        self.write(commands=[command("from pathlib import Path; Path('first').write_text('1')")])
        with self.target.open("a", encoding="utf-8") as stream:
            stream.write(
                '[[run.dev.setup]]\ndescription = "second"\ndir = "work"\ncommands = '
                + json.dumps(
                    [
                        command(
                            "from pathlib import Path; assert Path('first').read_text() == '1'; Path('second').write_text('2')"
                        ),
                        command("import sys; sys.exit(7)"),
                        command("from pathlib import Path; Path('never').touch()"),
                    ]
                )
                + "\n"
            )
        code, out, err = self.cli("--yes")
        self.assertEqual(code, 1)
        self.assertTrue((self.root / "work/second").exists())
        self.assertFalse((self.root / "work/never").exists())
        self.assertIn("exit 7", err)
        self.assertIn("sys.exit(7)", err)
        self.assertIn("setup-needed", out)

    def test_missing_program(self):
        self.write(commands=[["sk8r-nonexistent-program-setup-test"]])
        code, out, err = self.cli("--yes")
        self.assertEqual(code, 1)
        self.assertIn("setup command failed", err)
        self.assertIn("setup-needed", out)

    def test_setup_needed_warn_does_not_block_run(self):
        findings = profile_findings(load_config(self.root), "dev")
        report = Report(tuple(findings))
        self.assertTrue(report.ready)
        finding = next(f for f in findings if f.code == "setup-needed")
        self.assertEqual(finding.level, "warn")
        self.assertEqual(finding.fix.command, ("sk8r", "setup", "dev"))
        with patch("sk8r.launchers.launch", return_value="launched") as launch:
            self.assertEqual(run_cli("start", "dev", "--project", str(self.root))[0], 0)
            launch.assert_called_once()

    def test_bare_shim_resolution_and_execution(self):
        shim = self.root / "tool.CMD"
        self.write(commands=[["tool", "ordinary argument"]])
        with (
            patch("sk8r.doctor.which", return_value=str(shim)) as which,
            patch("sk8r.setup.subprocess") as processes,
        ):
            processes.run.return_value = subprocess.CompletedProcess([], 0)
            self.assertEqual(resolve_program(self.root, self.root / "work", "tool"), shim.resolve())
            self.assertEqual(self.cli("--yes")[0], 0)
            self.assertIn(call("tool"), which.call_args_list)
            processes.run.assert_called_once_with(
                [str(shim.resolve()), "ordinary argument"],
                cwd=self.root / "work",
                check=False,
                stdout=None,
                stderr=None,
            )

    def test_batch_unsafe_arguments_refused(self):
        for suffix in (".CMD", ".bat"):
            for argument in ('a"b', "%PATH%"):
                self.write(commands=[["tool", argument]])
                with (
                    patch("sk8r.setup.resolve_program", return_value=self.root / ("tool" + suffix)),
                    patch("sk8r.setup.subprocess") as processes,
                ):
                    code, _, err = self.cli("--yes")
                    self.assertEqual(code, 1)
                    self.assertIn("batch program arguments", err)
                    self.assertIn("tool", err)
                    processes.run.assert_not_called()

    def test_unresolved_command_never_runs(self):
        self.write(commands=[["missing-tool"]])
        with patch("sk8r.setup.resolve_program", return_value=None), patch("sk8r.setup.subprocess") as processes:
            code, _, err = self.cli("--yes")
            self.assertEqual(code, 1)
            self.assertIn("missing-tool", err)
            processes.run.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Windows batch and executable execution")
    def test_real_windows_shim_and_relative_python(self):
        folder = self.root / "work"
        shim = folder / "setup-test.CMD"
        shim.write_text("@echo off\necho ok> batch-marker\n", encoding="utf-8")
        python = folder / "python.exe"
        try:
            os.link(Path(sys.executable).resolve(), python)
        except OSError:  # e.g. the interpreter is on another drive, as on CI runners
            shutil.copy2(Path(sys.executable).resolve(), python)
        # Windows venv launchers need their base installation when relocated.
        (self.root / "pyvenv.cfg").write_text(f"home = {sys.base_prefix}\n", encoding="utf-8")
        self.write(
            commands=[
                ["setup-test"],
                ["./python", "-c", "from pathlib import Path; Path('marker').write_text('ok')"],
            ]
        )
        with patch.dict(os.environ, {"PATH": str(folder) + os.pathsep + os.environ["PATH"]}):
            code, _, err = self.cli("--yes")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue((folder / "batch-marker").is_file())
        self.assertEqual((folder / "marker").read_text(encoding="utf-8"), "ok")

    @unittest.skipIf(sys.platform == "win32", "POSIX executable script")
    def test_posix_relative_script_entry_folder(self):
        tool = self.root / "work" / "tool"
        tool.write_text("#!/bin/sh\nprintf ok > marker\n", encoding="utf-8")
        tool.chmod(0o755)
        self.write(commands=[["./tool"]])
        code, _, err = self.cli("--yes")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((tool.parent / "marker").read_text(encoding="utf-8"), "ok")

    def test_shim_pathext_resolution(self):
        candidate = self.root / "work" / "tool"
        shim = candidate.with_suffix(".CMD")
        shim.write_text("unused", encoding="utf-8")
        shim.chmod(0o755)
        self.assertEqual(path_program_resolved(self.root, candidate, "win32", ".EXE;.CMD"), shim.resolve())
        self.assertIsNone(path_program_resolved(self.root, candidate, "linux", ".CMD"))
        self.assertIsNone(path_program_resolved(self.root, candidate, "win32", ".EXE"))
