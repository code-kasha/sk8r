"""Regressions for the first adoption in a repository without sk8r settings."""

import json
import subprocess
from unittest import mock

from support import TempDirTestCase, fake_programs, init_repo, run_cli, write_config

from sk8r.doctor import resolve_program, same_installation
from sk8r.guide import load_guide
from sk8r.presets import detect, load_presets


class FirstTrialTests(TempDirTestCase):
    def repo(self):
        root = init_repo(self.tmp / "project")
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

    def test_guide_from_missing_config_through_setup_preview(self):
        fake_programs(self, "pnpm")
        root = self.repo()
        for name in (
            "backend/manage.py",
            "backend/requirements.txt",
            "frontend/package.json",
            "frontend/pnpm-lock.yaml",
            "frontend/vite.config.ts",
        ):
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.touch()
        code, out, _ = run_cli("doctor", "--project", str(root), "--json")
        report = json.loads(out)
        self.assertEqual(code, 0)
        self.assertTrue(report["ready"])
        self.assertFalse(any(f["level"] == "block" for f in report["findings"]))
        finding = next(f for f in report["findings"] if f["code"] == "config-missing")
        self.assertEqual(finding["fix"]["command"], ["sk8r", "run", "--dry-run"])
        self.assertIn("continue with step 2", load_guide()["steps"][0])
        _, out, err = run_cli(
            "run", "--no-setup", "--no-env", "--no-verify", "--project", str(root), "--dry-run", "--json"
        )
        self.assertEqual(json.loads(out)["identified"]["preset"], "django-vite")
        self.assertIn("partial: missing", err)
        self.assertFalse((root / "sk8r.toml").exists())
        code, _, err = run_cli(
            "run",
            "--no-setup",
            "--no-env",
            "--no-verify",
            "--project",
            str(root),
            "--yes",
            "--preset",
            "django-vite",
            "--set",
            "python=venv",
            "--set",
            "node=pnpm",
        )
        self.assertEqual(code, 0, err)
        self.assertTrue((root / "sk8r.toml").is_file())
        self.assertTrue((root / "t3.json").is_file())
        _, out, _ = run_cli("doctor", "--project", str(root), "--json")
        self.assertIn("setup-needed", [f["code"] for f in json.loads(out)["findings"]])
        _, out, _ = run_cli("setup", "dev", "--project", str(root), "--dry-run")
        self.assertIn('"python", "-m", "venv", ".venv"', out)
        self.assertIn('"-m", "pip", "install", "-r", "requirements.txt"', out)
        self.assertIn('"pnpm", "install"', out)

    def test_root_django_full_and_node_partial(self):
        root = self.repo()
        (root / "manage.py").touch()
        (root / "package.json").touch()
        self.assertEqual([m.preset.name for m in detect(root, load_presets()) if m.full], ["django"])
        _, out, err = run_cli(
            "run", "--no-setup", "--no-env", "--no-verify", "--project", str(root), "--dry-run", "--json"
        )
        self.assertEqual(json.loads(out)["identified"]["preset"], "django")
        self.assertIn("node-next (partial: missing next.config.*)", err)
        (root / "manage.py").unlink()
        code, out, _ = run_cli(
            "run", "--no-setup", "--no-env", "--no-verify", "--project", str(root), "--dry-run", "--json"
        )
        self.assertEqual(code, 1)
        self.assertIsNone(json.loads(out)["identified"]["preset"])

    def test_install_identity_both_platforms(self):
        for platform in ("win32", "linux"):
            suffix = ".exe" if platform == "win32" else ""
            launcher = self.tmp / "bin" / ("sk8r" + suffix)
            with mock.patch("sys.platform", platform), mock.patch("sys.executable", str(self.tmp / "tools/python")):
                with mock.patch("sys.argv", [str(launcher.with_suffix(""))]):
                    self.assertTrue(same_installation(str(launcher)))
                with mock.patch("sys.argv", [str(self.tmp / "project/.venv/bin/sk8r")]):
                    self.assertFalse(same_installation(str(launcher)))
                folder = self.tmp / platform
                python = folder / ".venv" / ("Scripts/python.exe" if platform == "win32" else "bin/python")
                python.parent.mkdir(parents=True)
                python.touch()
                python.chmod(0o755)
                self.assertEqual(resolve_program(self.tmp, folder, "{venv_python}"), python)

    def test_real_venv_setup_and_here_without_network(self):
        root = self.repo()
        (root / "requirements.txt").touch()
        write_config(
            root,
            """schema_version = 1
[project]
name = "fixture"
[[run.dev.tabs]]
title = "probe"
commands = [["{venv_python}", "-c", "import sys; assert sys.prefix != sys.base_prefix; print(1)"]]
[[run.dev.setup]]
description = "Empty requirements"
commands = [["python", "-m", "venv", ".venv"], ["{venv_python}", "-m", "pip", "install", "--no-index", "-r", "requirements.txt"]]
ready = [".venv"]
inputs = ["requirements.txt"]
""",
        )
        code, _, err = run_cli("setup", "dev", "--project", str(root), "--yes")
        self.assertEqual(code, 0, err)
        code, _, err = run_cli("start", "dev", "--project", str(root), "--tab", "probe", "--here")
        self.assertEqual(code, 0, err)
