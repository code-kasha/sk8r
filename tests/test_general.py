"""The light setup for a project that is not code (Phase 8, Step 8.2)."""

import json
import re
import subprocess
from unittest import mock

from support import TempDirTestCase, init_repo, run_cli, write_config

from sk8r.config import ConfigError, load_config
from sk8r.doctor import diagnose


class GeneralAdoptionTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "lab")
        self.git("symbolic-ref", "HEAD", "refs/heads/master")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        (self.root / "README.md").write_text("# Lab\n", encoding="utf-8")
        self.git("add", "README.md")
        self.git("commit", "-q", "-m", "init")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, check=True).stdout

    def cli(self, *args):
        return run_cli("pack", "init", "--general", "--project", str(self.root), *args)

    def test_dry_run_plans_and_writes_nothing(self):
        before = sorted(self.root.rglob("*"))
        code, out, _ = self.cli("--dry-run", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["kind"], "general")
        plan = "\n".join(data["plan"])
        for text in ('kind = "general"', 'log = "log.md"', "general template", "log.md, the project's dated log"):
            self.assertIn(text, plan)
        self.assertEqual(before, sorted(self.root.rglob("*")))
        with mock.patch("sys.stdin.isatty", return_value=False):
            self.assertEqual(self.cli()[0], 1)
        self.assertFalse((self.root / "sk8r.toml").exists())

    def test_adopt_then_undo(self):
        self.assertEqual(self.cli("--yes")[0], 0)
        config = load_config(self.root)
        self.assertEqual(config.project.kind, "general")
        self.assertEqual(str(config.project.log), "log.md")
        self.assertEqual(config.run, {})
        self.assertIn("log.md", config.records())
        pack = (self.root / "docs/context-pack.md").read_text(encoding="utf-8")
        for text in ("Where things live", "Current state", "Rules for sessions", "incomplete backup is no backup"):
            self.assertIn(text, pack)
        self.assertIn("- The application: its install folder.", pack)
        self.assertIn("- Settings or data: their folders (AppData, Documents, Saved Games).", pack)
        self.assertIn("0/2", pack)  # the generated block was filled
        log = (self.root / "log.md").read_text(encoding="utf-8")
        self.assertRegex(log, r"## 1\. \d{4}-\d{2}-\d{2} — Started")
        agents = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("latest entries of `log.md`", agents)
        self.assertIn("back up", agents)
        plan = (self.root / "TODO.md").read_text(encoding="utf-8")
        self.assertIn("Write down the next thing to do", plan)
        self.assertNotIn("Back up", plan)
        self.assertEqual(self.git("diff", "--cached"), b"")  # nothing staged
        self.assertEqual((self.root / "README.md").read_text(encoding="utf-8"), "# Lab\n")
        code, out, _ = run_cli("status", "--json", "--project", str(self.root))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["progress"]["total"], 2)
        self.assertEqual(run_cli("undo", "--yes", "--project", str(self.root))[0], 0)
        for name in ("sk8r.toml", "TODO.md", "AGENTS.md", "log.md", "docs/context-pack.md"):
            self.assertFalse((self.root / name).exists(), name)
        self.assertFalse((self.root / "docs").exists())

    def test_starter_plan_for_declared_folders_keeps_backup_task(self):
        write_config(
            self.root, 'schema_version = 1\n[project]\nname = "lab"\n[folders.saves]\nbase = "home"\npath = "saves"\n'
        )
        code, _, error = self.cli("--yes")
        self.assertEqual(code, 0, error)
        self.assertIn("Back up what is there now", (self.root / "TODO.md").read_text(encoding="utf-8"))

    def test_existing_records_are_kept(self):
        (self.root / "LOG.md").write_text("# My log\n", encoding="utf-8")
        (self.root / "TODO.md").write_text("- [ ] Mine\n", encoding="utf-8")
        (self.root / "AGENTS.md").write_text("Mine.\n", encoding="utf-8")
        self.assertEqual(self.cli("--yes")[0], 0)
        self.assertEqual((self.root / "LOG.md").read_text(encoding="utf-8"), "# My log\n")
        self.assertEqual(sorted(p.name for p in self.root.iterdir() if p.name.lower() == "log.md"), ["LOG.md"])
        plan = (self.root / "TODO.md").read_text(encoding="utf-8")
        self.assertIn("## Pulse\n", plan)
        self.assertTrue(plan.endswith("- [ ] Mine\n"))
        self.assertTrue((self.root / "AGENTS.md").read_text(encoding="utf-8").startswith("Mine.\n"))
        self.assertEqual(str(load_config(self.root).project.log), "LOG.md")

    def test_chosen_log_path(self):
        self.assertEqual(self.cli("--yes", "--log", "notes/journal.md")[0], 0)
        self.assertTrue((self.root / "notes/journal.md").is_file())
        self.assertEqual(str(load_config(self.root).project.log), "notes/journal.md")

    def test_refusals(self):
        write_config(self.root, 'schema_version = 1\n\n[project]\nname = "lab"\nkind = "code"\n')
        code, _, err = self.cli("--dry-run")
        self.assertEqual(code, 1)
        self.assertIn('kind = "code"', err)
        write_config(
            self.root,
            'schema_version = 1\n\n[project]\nname = "lab"\n\n[run.dev]\n[[run.dev.tabs]]\n'
            'title = "a"\ncommands = [["python", "-V"]]\n',
        )
        code, _, err = self.cli("--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("run profiles", err)
        (self.root / "sk8r.toml").unlink()
        code, _, err = run_cli("pack", "init", "--log", "x.md", "--dry-run", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("only with --general", err)
        code, _, err = run_cli("pack", "--general", "--project", str(self.root))
        self.assertEqual(code, 2)
        self.assertIn("only to sk8r pack init", err)
        self.assertFalse((self.root / "sk8r.toml").exists())

    def test_doctor_leaves_out_the_run_kit(self):
        self.assertEqual(self.cli("--yes")[0], 0)
        codes = [finding.code for finding in diagnose(self.root).findings]
        self.assertIn("project-general", codes)
        for absent in ("launcher-ready", "launcher-fallback", "trust-needed", "log-missing"):
            self.assertNotIn(absent, codes)
        (self.root / "log.md").unlink()
        codes = [finding.code for finding in diagnose(self.root).findings]
        self.assertIn("log-missing", codes)

    def test_doctor_warns_about_run_profiles(self):
        write_config(
            self.root,
            'schema_version = 1\n\n[project]\nname = "lab"\nkind = "general"\n\n[run.dev]\n[[run.dev.tabs]]\n'
            'title = "a"\ncommands = [["python", "-V"]]\n',
        )
        codes = [finding.code for finding in diagnose(self.root).findings]
        self.assertIn("general-run-profiles", codes)
        self.assertNotIn("profile-ready", codes)

    def test_run_refuses_a_general_project(self):
        write_config(self.root, 'schema_version = 1\n\n[project]\nname = "lab"\nkind = "general"\n')
        code, _, err = run_cli("run", "--dry-run", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("general project", err)

    def test_config_check_and_validation(self):
        write_config(self.root, 'schema_version = 1\n\n[project]\nname = "lab"\nkind = "general"\nlog = "log.md"\n')
        code, out, _ = run_cli("config", "check", "--project", str(self.root))
        self.assertEqual(code, 0)
        self.assertIn("kind: general", out)
        for bad, where in (('kind = "game"', "project.kind"), ('log = "../log.md"', "project.log")):
            with self.subTest(bad=bad):
                write_config(self.root, f'schema_version = 1\n\n[project]\nname = "lab"\n{bad}\n')
                with self.assertRaises(ConfigError) as caught:
                    load_config(self.root)
                self.assertTrue(re.search(re.escape(where), caught.exception.describe()))

    def test_missing_config_suggests_general(self):
        finding = next(f for f in diagnose(self.root).findings if f.code == "config-missing")
        self.assertIn("sk8r pack init --general", finding.fix.text)
