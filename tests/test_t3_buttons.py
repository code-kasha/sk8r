"""T3 button ids within T3's rule (G7) and one blocked profile not costing the others (G2)."""

import itertools
import json
import sys
import tomllib
from dataclasses import replace
from pathlib import Path

from support import TempDirTestCase, init_repo, run_cli

from sk8r.config import load_config, parse_config
from sk8r.git import run_git
from sk8r.presets import load_presets
from sk8r.t3 import T3_ID, T3_ID_LIMIT, build_scripts
from sk8r.tomlwriter import dump_profiles


def config_from(run: dict, root: Path = Path("sk8r.toml")):
    return parse_config({"schema_version": 1, "project": {"name": "t"}, "run": run}, source=root)


class ButtonIdTests(TempDirTestCase):
    def assert_t3_ids(self, scripts):
        ids = [s["id"] for s in scripts]
        for script_id in ids:
            self.assertRegex(script_id, rf"^{T3_ID.pattern}$")
            self.assertTrue(script_id.startswith("sk8r-"), script_id)
        self.assertEqual(len(ids), len(set(ids)), ids)

    def test_every_preset_choice_fits_t3(self):
        count = 0
        for preset in load_presets():
            prefixes = [param for param in preset.params.values() if param.kind == "prefix"]
            for combination in itertools.product(*(param.choices for param in prefixes)):
                overrides = dict(zip((param.name for param in prefixes), combination))
                with self.subTest(preset=preset.name, **overrides):
                    run = tomllib.loads(dump_profiles(preset.render(overrides)))["run"]
                    self.assert_t3_ids(build_scripts(config_from(run), trusted=True))
                    count += 1
        self.assertGreater(count, 30)

    def test_crono_variant_check_is_shortened_and_stable(self):
        tab = {"title": "backend", "commands": [["python"]], "preview_url": "http://localhost:8000"}
        run = {
            "dev": {
                "tabs": [tab, {"title": "phone", "commands": [["node"]]}],
                "variants": {"phone": {"replace": {"backend": [["python", "-X"]]}}},
                "setup": [{"description": "install", "commands": [["poetry", "install"]]}],
            }
        }
        config = config_from(run)
        scripts = build_scripts(config)
        self.assert_t3_ids(scripts)
        by_name = {s["name"]: s["id"] for s in scripts}
        self.assertEqual(by_name["backend"], "sk8r-dev-backend")
        self.assertEqual(by_name["backend check"], "sk8r-dev-backend-check")
        long_id = by_name["backend check (phone)"]
        self.assertEqual(len(long_id), T3_ID_LIMIT)
        self.assertTrue(long_id.startswith("sk8r-dev-phone-"))
        self.assertEqual(by_name["dev setup"], "sk8r-dev-setup")
        profile = config.run["dev"]
        reordered = replace(config, run={"dev": replace(profile, tabs=tuple(reversed(profile.tabs)))})
        self.assertEqual(by_name, {s["name"]: s["id"] for s in build_scripts(reordered)})

    def test_names_t3_would_refuse_become_valid(self):
        long_name = "Very_Long_Profile_Name_Here"
        run = {
            long_name: {
                "tabs": [{"title": "Front.End_App", "commands": [["x"]], "preview_url": "http://127.0.0.1:3000"}],
                "variants": {"LAN_mode": {"replace": {"Front.End_App": [["y"]]}}},
                "setup": [{"description": "i", "commands": [["x"]]}],
            },
            "dev": {
                "tabs": [{"title": "setup", "commands": [["x"]]}],
                "setup": [{"description": "i", "commands": [["x"]]}],
            },
        }
        scripts = build_scripts(config_from(run), trusted=True)
        self.assert_t3_ids(scripts)
        commands = {s["command"] for s in scripts}
        self.assertIn(f"sk8r setup {long_name} --yes", commands)
        self.assertIn(f"sk8r start {long_name} LAN_mode --tab Front.End_App --here", commands)
        self.assertIn("sk8r-dev-setup", {s["id"] for s in scripts})


class BlockedProfileTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        run_git(
            ["-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "--allow-empty", "-m", "x"], self.root
        )
        tab = '[[run.{name}.tabs]]\ntitle = "app"\ncommands = [[{python}, "-c", "pass"]]\n'
        python = json.dumps(sys.executable)
        (self.root / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "test"\n'
            + tab.format(name="dev", python=python)
            + '[run.web]\nrequires = ["pages/index.html"]\n'
            + tab.format(name="web", python=python),
            encoding="utf-8",
        )

    def cli(self, *args):
        return run_cli(
            "run", "--no-setup", "--no-env", "--no-verify", "--t3", "file", "--project", str(self.root), *args
        )

    def test_blocked_profile_skips_only_its_buttons(self):
        code, out, err = self.cli("--yes", "--json")
        self.assertEqual(code, 0, out + err)
        data = json.loads(out)
        self.assertEqual(data["skipped_profiles"], ["web"])
        self.assertIn("Left out of T3 for now: web", err)
        self.assertEqual(data["states"]["web"]["launched"]["app"]["reason"], "left out: doctor blocked this profile")
        written = json.loads((self.root / "t3.json").read_text(encoding="utf-8"))["scripts"]
        self.assertEqual([s["id"] for s in written], ["sk8r-dev-app"])
        codes = [f["code"] for f in json.loads(run_cli("doctor", "--json", "--project", str(self.root))[1])["findings"]]
        self.assertIn("requires-missing", codes)
        self.assertNotIn("t3-file-stale", codes)

        (self.root / "pages").mkdir()
        (self.root / "pages" / "index.html").write_text("", encoding="utf-8")
        codes = [f["code"] for f in json.loads(run_cli("doctor", "--json", "--project", str(self.root))[1])["findings"]]
        self.assertIn("t3-file-stale", codes)
        code, out, err = self.cli("--yes", "--json")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["skipped_profiles"], [])
        written = json.loads((self.root / "t3.json").read_text(encoding="utf-8"))["scripts"]
        self.assertEqual([s["id"] for s in written], ["sk8r-dev-app", "sk8r-web-app"])

    def test_every_profile_blocked_writes_nothing(self):
        text = (self.root / "sk8r.toml").read_text(encoding="utf-8")
        (self.root / "sk8r.toml").write_text(
            text.replace("[[run.dev.tabs]]", '[run.dev]\nrequires = ["missing.txt"]\n[[run.dev.tabs]]'),
            encoding="utf-8",
        )
        code, out, _ = self.cli("--yes", "--json")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["skipped_profiles"], ["dev", "web"])
        self.assertFalse((self.root / "t3.json").exists())
        self.assertTrue(load_config(self.root).run)
