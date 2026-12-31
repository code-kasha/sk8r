"""
Written by: Gemini 4 Neon
Reviewed by: Claude Opus 5.6
Date: 2026-12-31
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from sk8r.cli import EXIT_ERROR
from tests.support import copy_repo
from tests.test_cli_ext import (
    _install_temp_extension_site,
    _parse_json,
    _plant_repo_local_impersonator,
    _run_in_process,
)


class CliExtErrorTests(unittest.TestCase):
    def _assert_err(self, res: subprocess.CompletedProcess[str], *, expect: str) -> None:
        self.assertEqual(res.returncode, EXIT_ERROR)
        self.assertEqual(res.stdout, "")
        payload = _parse_json(res.stderr)
        self.assertEqual(payload["error"], "ExtensionError")
        self.assertNotIn("EVIL", payload["message"])
        self.assertIn(expect, payload["message"])

    def test_cli_ext_factory_command_and_validator_error_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, state, site = Path(tmp) / "proj", Path(tmp) / "state", Path(tmp) / "site"
            poison_marker = Path(tmp) / "poison.imported"
            copy_repo(root, commit=False, configure_user=True)
            _install_temp_extension_site(site, poison_marker)
            _plant_repo_local_impersonator(root)
            base = ["--project", str(root), "--state-dir", str(state)]

            iso = _run_in_process([*base, "--ext", "apifact", "--ext", "demo", "ext", "list", "--json"], [site], cwd=root)
            self.assertEqual(iso.returncode, EXIT_ERROR)
            self.assertEqual(iso.stderr, "")
            iso_data = _parse_json(iso.stdout)
            self.assertEqual([x["name"] for x in iso_data["loaded"]], ["demo"])
            self.assertEqual(iso_data["failures"][0]["name"], "apifact")

            cfg = root / "sk8r.toml"
            cfg.write_text("schema_version = 1\n[demo]\nflag = 'bad'\n", encoding="utf-8")
            (site / "lazy_helper.py").write_text(
                "from pathlib import Path\nPath(__file__).with_name('validator-imported').touch()\nORIGIN = 'trusted-lazy'\n",
                encoding="utf-8",
            )
            val_doc = _run_in_process([*base, "--ext", "demo", "doctor", "--quick", "--json"], [site], cwd=root)
            self.assertEqual(val_doc.returncode, EXIT_ERROR)
            self.assertEqual(val_doc.stderr, "")
            val_text = json.dumps(_parse_json(val_doc.stdout))
            self.assertIn("demo.flag", val_text)
            self.assertNotIn("trusted-lazy", val_text)
            self.assertTrue((site / "validator-imported").exists())
            self.assertNotIn("EVIL", val_text)
            cfg.unlink()

            for cmd_name, expect in (
                ("demo.err", "trusted-lazy"),
                ("demo.oserr", "trusted-lazy"),
                ("demo.evilext", "trusted-lazy"),
                ("demo.brokenres", "RuntimeError"),
                ("demo.clsres", "bad"),
            ):
                with self.subTest(cmd=cmd_name):
                    self._assert_err(
                        _run_in_process([*base, "--ext", "demo", "ext", "run", cmd_name, "--json"], [site], cwd=root),
                        expect=expect,
                    )

            for ext_name, expect in (
                ("evilfact", "trusted-lazy"),
                ("exitfact", "RuntimeError"),
                ("clsfact", "plain"),
            ):
                with self.subTest(ext=ext_name):
                    self._assert_err(
                        _run_in_process([*base, "--ext", ext_name, "status", "--json"], [site], cwd=root),
                        expect=expect,
                    )
            self.assertFalse(poison_marker.exists())


if __name__ == "__main__":
    unittest.main()
