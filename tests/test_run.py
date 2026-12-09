"""Compatibility for positional launch invocations."""

import unittest

from support import run_cli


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
