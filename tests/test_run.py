"""Compatibility for positional launch invocations."""

import unittest

from support import TempDirTestCase, init_repo, run_cli, write_config


class RunNoticeTests(unittest.TestCase):
    def test_positional_launch_moved(self):
        for args in (("dev",), ("dev", "phone")):
            code, out, err = run_cli("run", *args)
            self.assertEqual((code, out), (2, ""))
            self.assertIn("launching moved to sk8r start " + " ".join(args), err)

    def test_run_help_hides_legacy_positionals(self):
        code, out, err = run_cli("run", "--help")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("usage: sk8r run", out)
        self.assertIn("--dry-run", out)
        for legacy in ("[profile]", "[variant]", "positional arguments:"):
            self.assertNotIn(legacy, out)

    def test_legacy_launch_hint_preserves_shared_options(self):
        code, out, err = run_cli("run", "check", "--dry-run", "--no-verify")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "sk8r: launching moved to sk8r start check --dry-run\n")
        code, out, err = run_cli("--defaults", "user defaults.toml", "run", "dev", "phone", "--project", "my repo")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(
            err, "sk8r: launching moved to sk8r '--defaults=user defaults.toml' start dev phone '--project=my repo'\n"
        )


class RunFindingsTests(TempDirTestCase):
    def test_optional_hook_note_stays_in_doctor(self):
        root = init_repo(self.tmp / "project")
        write_config(
            root,
            'schema_version = 1\n[project]\nname = "sample"\n'
            '[run.dev]\n[[run.dev.tabs]]\ntitle = "app"\ncommands = [["git", "--version"]]\n',
        )
        _, out, _ = run_cli("run", "--project", str(root), "--dry-run", "--t3", "off")
        self.assertIn("block [repository-no-commit]", out)
        self.assertNotIn("context-hook-missing", out)
        _, out, _ = run_cli("doctor", "--project", str(root))
        self.assertIn("context-hook-missing", out)
