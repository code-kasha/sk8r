"""Regressions for the first adoption in a repository without sk8r settings."""

import json
import os
import subprocess
from unittest import mock

from support import TempDirTestCase, fake_programs, init_repo, run_cli, write_config

from sk8r.doctor import resolve_program, same_installation
from sk8r.guide import load_guide
from sk8r.presets import detect, load_preset, load_presets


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

    def django_project(self):
        root = self.repo()
        (root / "manage.py").write_text(
            'import os, sys\nos.environ.setdefault("DJANGO_SETTINGS_MODULE", "demo.settings")\n'
            "from django.core.management import execute_from_command_line\nexecute_from_command_line(sys.argv)\n",
            encoding="utf-8",
        )
        (root / "demo").mkdir()
        settings = root / "demo/settings.py"
        settings.write_text(
            "from pathlib import Path\nimport os\nBASE_DIR = Path(__file__).resolve().parent.parent\n"
            'if "DATABASE_URL" in os.environ:\n    DATABASES = configure_postgres()\nelse:\n'
            '    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}\n'
            'raise AssertionError("the planner must never execute this module")\n',
            encoding="utf-8",
        )
        return root, settings

    def test_django_migration_plan_uses_the_selected_python(self):
        root, _ = self.django_project()
        preset = load_preset("django")
        for choice, prefix in (
            ("plain", ["python"]),
            ("venv", ["{venv_python}"]),
            ("uv", ["uv", "run", "python"]),
            ("poetry", ["poetry", "run", "python"]),
        ):
            with self.subTest(choice=choice):
                setup = preset.render({"python": choice}, root=root)["dev"]["setup"][-1]
                self.assertEqual(setup["commands"], [[*prefix, "manage.py", "migrate", "--noinput"]])
                self.assertEqual(setup["sqlite_database"], "db.sqlite3")
        code, out, err = run_cli("run", "--project", str(root), "--dry-run", "--t3", "off", "--json")
        self.assertEqual(code, 0, err)
        self.assertTrue(any(action.get("sqlite_database") == "db.sqlite3" for action in json.loads(out)["plan"]))
        self.assertFalse((root / "db.sqlite3").exists())
        self.assertFalse((root / "sk8r.toml").exists())

    def test_server_and_unknown_django_settings_require_manual_migration(self):
        fake_programs(self, "python")  # a Linux without `python` would rightly get `python3`
        root, settings = self.django_project()
        args = ("run", "--project", str(root), "--dry-run", "--t3", "off", "--json")
        for case in ("postgres", "unknown", "sqlite-outside"):
            with self.subTest(case=case):
                if case == "unknown":
                    settings.write_text("DATABASES = pick_database()\n", encoding="utf-8")
                if case == "sqlite-outside":
                    settings.write_text(
                        'DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": "../out.sqlite3"}}\n',
                        encoding="utf-8",
                    )
                overrides = {"DATABASE_URL": "postgresql://example.invalid/db"} if case == "postgres" else {}
                with mock.patch.dict(os.environ, overrides):
                    code, out, err = run_cli(*args)
                self.assertEqual(code, 0, err)
                data = json.loads(out)
                self.assertFalse(any(action.get("sqlite_database") for action in data["plan"]))
                finding = next(f for f in data["doctor"]["findings"] if f["code"] == "django-database-manual")
                self.assertEqual(finding["fix"]["command"], ["python", "manage.py", "migrate", "--noinput"])
                self.assertNotIn("example.invalid", out + err)

    def test_generated_django_profile_can_be_replaced_after_settings_change(self):
        root, _ = self.django_project()
        args = ("init", "--project", str(root), "--preset", "django")
        code, out, err = run_cli(*args, "--yes")
        self.assertEqual(code, 0, out + err)
        config = root / "sk8r.toml"
        original = config.read_text(encoding="utf-8")
        self.assertIn('sqlite_database = "db.sqlite3"', original)
        with mock.patch.dict(os.environ, {"DATABASE_URL": "postgresql://example.invalid/db"}):
            code, out, err = run_cli(*args, "--replace", "dev", "--dry-run")
            self.assertEqual(code, 0, out + err)
            self.assertIn('-sqlite_database = "db.sqlite3"', out)
            self.assertEqual(config.read_text(encoding="utf-8"), original)
            config.write_text(
                original.replace('sqlite_database = "db.sqlite3"', 'sqlite_database = "elsewhere.sqlite3"'),
                encoding="utf-8",
            )
            code, out, err = run_cli(*args, "--replace", "dev", "--dry-run")
            self.assertEqual(code, 1, out + err)
            self.assertIn("Generated block was modified", err)

    def test_doctor_points_a_changed_django_database_at_the_setup_folder(self):
        root, _ = self.django_project()
        code, out, err = run_cli("init", "--project", str(root), "--preset", "django", "--yes")
        self.assertEqual(code, 0, out + err)
        (root / "web").mkdir()  # a later tab in another folder must not lend the setup entry its folder
        config = root / "sk8r.toml"
        text = config.read_text(encoding="utf-8").replace(
            'sqlite_database = "db.sqlite3"', 'sqlite_database = "elsewhere.sqlite3"'
        )
        tab = '[[run.dev.tabs]]\ntitle = "web"\ndir = "web"\ncommands = [["python", "-V"]]\n\n'
        config.write_text(text.replace("[[run.dev.setup]]", tab + "[[run.dev.setup]]", 1), encoding="utf-8")
        code, out, err = run_cli("doctor", "--json", "--project", str(root))
        findings = [f for f in json.loads(out)["findings"] if f["code"] == "django-database-changed"]
        self.assertEqual(len(findings), 1, out + err)
        self.assertEqual(findings[0]["fix"]["dir"], str(root))

    def test_django_records_migrations_and_checks_the_effective_database(self):
        root, _ = self.django_project()
        for path, text in {
            "django/conf/__init__.py": (
                "import os\nfrom types import SimpleNamespace\n"
                'settings = SimpleNamespace(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", '
                '"NAME": os.getenv("SK8R_TEST_RUNTIME_NAME", "db.sqlite3")}})\n'
            ),
            "django/core/management.py": (
                "from django.conf import settings\nfrom django.db.backends.base.base import BaseDatabaseWrapper\n"
                "def execute_from_command_line(argv):\n    connection = BaseDatabaseWrapper()\n"
                '    connection.alias = "default"\n    connection.settings_dict = settings.DATABASES["default"]\n'
                "    connection.connect()\n"
            ),
            "django/db/backends/base/base.py": (
                "from pathlib import Path\nclass BaseDatabaseWrapper:\n    def connect(self):\n"
                '        with Path(self.settings_dict["NAME"]).open("ab") as db:\n            db.write(b"migrated\\n")\n'
            ),
        }.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        (root / "django/__init__.py").touch()  # Use the fixture even if Django is installed.
        args = ("run", "--project", str(root), "--t3", "off", "--no-verify", "--json", "--yes")
        for attempt in range(2):
            code, out, err = run_cli(*args)
            self.assertEqual(code, 0, out + err)
            self.assertEqual(any(a.get("sqlite_database") for a in json.loads(out)["plan"]), attempt == 0)
            self.assertEqual((root / "db.sqlite3").read_bytes(), b"migrated\n")
        migration = root / "demo/migrations/0001_initial.py"
        migration.parent.mkdir()
        migration.touch()
        code, out, err = run_cli(*args)
        self.assertEqual(code, 0, out + err)
        self.assertEqual((root / "db.sqlite3").read_bytes(), b"migrated\nmigrated\n")
        migration.write_text("# Changed migration input\n", encoding="utf-8")
        outside = self.tmp / "outside.sqlite3"
        with mock.patch.dict(os.environ, {"SK8R_TEST_RUNTIME_NAME": str(outside)}):
            code, _, err = run_cli(*args)
        self.assertEqual(code, 1, err)
        self.assertIn("approved project path", err)
        self.assertFalse(outside.exists())

    def test_guide_from_missing_config_through_setup_preview(self):
        fake_programs(self, "pnpm", "python")  # a Linux without `python` would rightly get `python3`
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

    def test_django_plan_prefers_dev_and_warns_when_production_requirements_are_selected(self):
        root = self.repo()
        (root / "manage.py").touch()
        (root / "requirements").mkdir()
        (root / "requirements.txt").write_text("-r requirements/production.txt\n", encoding="utf-8")
        (root / "requirements/production.txt").write_text("-r base.txt\nUWSGI>=2.0,<3\n", encoding="utf-8")
        (root / "requirements/base.txt").write_text("Django>=6.0\n", encoding="utf-8")
        dev_file = root / "requirements/development.txt"
        dev_file.write_text("-r base.txt\nruff\n", encoding="utf-8")
        args = ("run", "--project", str(root), "--t3", "off", "--json")
        warning = "python-requirements-uwsgi"

        with mock.patch("sys.platform", "win32"):
            code, out, err = run_cli(*args, "--dry-run")
            self.assertEqual(code, 0, err)
            data = json.loads(out)
            self.assertEqual(data["identified"]["choices"]["requirements"]["value"], "requirements/development.txt")
            setup = next(item for item in data["plan"] if item["action"] == "setup")
            self.assertEqual(setup["commands"][-1][-2:], ["-r", "requirements/development.txt"])
            self.assertNotIn(warning, [f["code"] for f in data["doctor"]["findings"]])
            code, out, err = run_cli(*args, "--dry-run", "--set", "requirements=requirements.txt")
            self.assertEqual(code, 0, err)
            self.assertIn("requirements/production.txt", err)
            self.assertIn("--set requirements=<file>", err)
            data = json.loads(out)
            self.assertEqual(data["identified"]["choices"]["requirements"]["source"], "explicit")
            setup = next(item for item in data["plan"] if item["action"] == "setup")
            self.assertEqual(setup["commands"][-1][-2:], ["-r", "requirements.txt"])
            dev_file.unlink()
            # The root file still takes precedence over a base file that could omit local dependencies.
            code, out, err = run_cli(*args, "--yes", "--no-setup", "--no-env", "--no-verify")
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["identified"]["choices"]["requirements"]["value"], "requirements.txt")
            _, out, _ = run_cli("doctor", "--project", str(root), "--json")
            finding = next(f for f in json.loads(out)["findings"] if f["code"] == warning)
            self.assertEqual(finding["level"], "warn")
            self.assertIn("uWSGI", finding["message"])
            self.assertIn("requirements/production.txt", finding["message"])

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
commands = [["{venv_python}", "-c", "import sys; assert sys.prefix != sys.base_prefix"]]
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
