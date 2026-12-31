"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Claude Opus 5.6, GPT-6.3 Astra
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from sk8r.cli import EXIT_ERROR, EXIT_OK
from tests.cli_ext_support import (
    install_demo_extension_site,
    parse_json_object,
    plant_repo_local_impersonator,
    run_cli_in_process,
    run_cli_module,
)
from tests.support import copy_repo


class CliExtTests(unittest.TestCase):
    def _assert_err(self, res: subprocess.CompletedProcess[str], *, expect: str | None = None) -> None:
        self.assertEqual(res.returncode, EXIT_ERROR)
        self.assertEqual(res.stdout, "")
        payload = parse_json_object(res.stderr)
        self.assertEqual(payload["error"], "ExtensionError")
        self.assertNotIn("EVIL", payload["message"])
        if expect is not None:
            self.assertIn(expect, payload["message"])

    def test_cli_ext_opt_in_impersonation_and_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, state, site = Path(tmp) / "proj", Path(tmp) / "state", Path(tmp) / "site"
            poison_marker = Path(tmp) / "poison.imported"
            copy_repo(root, commit=False, configure_user=True)
            install_demo_extension_site(site, poison_marker)
            plant_repo_local_impersonator(root)
            base = ["--project", str(root), "--state-dir", str(state)]

            listed = run_cli_module([*base, "--ext", "demo", "ext", "list", "--json"], [site, site], cwd=root)
            self.assertEqual(listed.returncode, EXIT_OK, listed.stderr)
            self.assertEqual(listed.stderr, "")
            ljson = parse_json_object(listed.stdout)
            avail = [e["name"] for e in ljson["available"]]
            self.assertEqual(avail.count("demo"), 1)
            self.assertTrue({"demo", "poison"} <= set(avail))
            self.assertNotIn("evil", avail)
            self.assertEqual({c["name"]: c["summary"] for c in ljson["loaded"][0]["commands"]}["demo.greet"], "Greet")
            self.assertFalse(poison_marker.exists())

            self._assert_err(run_cli_module([*base, "--ext", "evil", "ext", "list", "--json"], [site], cwd=root))

            ran = run_cli_module(
                [*base, "--ext", "demo", "ext", "--ext", "demo", "run", "demo.greet", "--json", "--", "--loud", "world"],
                [site, site],
                cwd=root,
            )
            self.assertEqual(ran.returncode, EXIT_OK, ran.stderr)
            self.assertEqual(ran.stderr, "")
            self.assertEqual(
                parse_json_object(ran.stdout)["result"],
                {"origin": "trusted-site", "lazy": "trusted-lazy", "joined": "--loud world", "count": 2},
            )

            cfg = root / "sk8r.toml"
            cfg.write_text("schema_version = 1\n[extensions]\nload = ['poison']\n", encoding="utf-8")
            self.assertEqual(run_cli_module([*base, "status", "--json"], [site], cwd=root).returncode, EXIT_OK)
            self.assertEqual(run_cli_in_process([*base, "doctor", "--quick", "--json"], [site], cwd=root).returncode, EXIT_ERROR)
            self.assertFalse(poison_marker.exists())
            cfg.unlink()

            strsub = run_cli_module([*base, "--ext", "demo", "ext", "run", "demo.strsub", "--json"], [site], cwd=root)
            self.assertEqual(strsub.returncode, EXIT_OK, strsub.stderr)
            self.assertEqual(parse_json_object(strsub.stdout)["result"], "plain-text")
            strsub_txt = run_cli_module([*base, "--ext", "demo", "ext", "run", "demo.strsub"], [site], cwd=root)
            self.assertEqual(strsub_txt.returncode, EXIT_OK, strsub_txt.stderr)
            self.assertEqual(strsub_txt.stdout.strip(), "plain-text")

            self.assertEqual(
                parse_json_object(run_cli_in_process([*base, "--ext", "demo", "ext", "run", "demo.greet", "--json", "hi"], [site], cwd=root).stdout)["args"],
                ["hi"],
            )
            self.assertEqual(
                parse_json_object(run_cli_in_process([*base, "--ext", "demo", "ext", "run", "demo.greet", "--json", "--", "--", "--a"], [site], cwd=root).stdout)["args"],
                ["--", "--a"],
            )

            plan = run_cli_module([*base, "--ext", "demo", "setup", "plan", "--mode", "project", "--json"], [site], cwd=root)
            self.assertEqual(plan.returncode, EXIT_OK, plan.stderr)
            self.assertEqual(plan.stderr, "")
            self.assertTrue(any(a["description"] == "Write demo" for a in parse_json_object(plan.stdout)["actions"]))
            self.assertEqual(run_cli_in_process([*base, "--ext", "demo", "setup", "apply", "--mode", "project", "--yes"], [site], cwd=root).returncode, EXIT_OK)
            doc = run_cli_module([*base, "--ext", "demo", "doctor", "--json"], [site], cwd=root)
            self.assertEqual(doc.returncode, EXIT_OK, doc.stderr)
            self.assertIn("D01", parse_json_object(doc.stdout)["checks_run"])

            deny_dict = root / "deny-dict.flag"
            deny_dict.write_text("stop\n", encoding="utf-8")
            self._assert_err(
                run_cli_module([*base, "--ext", "demo", "pulse", "set", "--next", "blocked", "--json"], [site], cwd=root),
                expect="trusted-lazy",
            )
            deny_dict.unlink()

            deny_false = root / "deny-false.flag"
            deny_false.write_text("stop\n", encoding="utf-8")
            self._assert_err(
                run_cli_in_process([*base, "--ext", "demo", "pulse", "set", "--next", "blocked", "--json"], [site], cwd=root),
                expect="`demo`",
            )
            deny_false.unlink()

            (root / "deny-all.flag").write_text("stop\n", encoding="utf-8")
            for gated in (
                [*base, "--ext", "demo", "commit", "-m", "no", "--path", "deny-all.flag", "--yes", "--json"],
                [*base, "--ext", "demo", "pulse", "set", "--next", "blocked", "--json"],
                [*base, "--ext", "demo", "log", "append", "blocked", "--json"],
                [*base, "--ext", "demo", "undo", "restore", "--yes", "--json"],
            ):
                self._assert_err(run_cli_in_process(gated, [site], cwd=root), expect="blocked by demo gate")
            self.assertFalse(poison_marker.exists())


if __name__ == "__main__":
    unittest.main()
