"""A repository's own presets (G1) and Expo apps inside a workspace (G4)."""

import json

from support import TempDirTestCase, init_repo, run_cli, symlink_or_skip

from sk8r.git import run_git
from sk8r.presets import PresetError, detect, load_preset, load_presets, preset_drift, preset_names

PRESET = """preset_version = 1

[preset]
name = "{name}"
description = "This project's own profiles"
tags = ["django"]
maintainers = ["sk8r"]
detect = ["backend/manage.py"]

[preset.written_for]
django = "5.2"

[run.dev]
description = "Backend"

[[run.dev.tabs]]
title = "backend"
dir = "backend"
commands = [["python", "manage.py", "runserver", "{port}"]]
"""


class ProjectPresetTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        run_git(
            ["-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "--allow-empty", "-m", "x"], self.root
        )
        (self.root / "backend").mkdir()
        (self.root / "backend" / "manage.py").write_text("", encoding="utf-8")
        self.folder = self.root / ".sk8r" / "presets"
        self.folder.mkdir(parents=True)

    def write_preset(self, name="ledger", port="8000"):
        (self.folder / f"{name}.toml").write_text(PRESET.format(name=name, port=port), encoding="utf-8")

    def codes(self):
        data = json.loads(run_cli("doctor", "--json", "--project", str(self.root))[1])
        return {f["code"]: f for f in data["findings"]}

    def test_found_first_and_labelled(self):
        self.write_preset()
        self.write_preset("django")
        self.assertIn("ledger", preset_names(self.root))
        self.assertNotIn("ledger", preset_names())
        ledger = load_preset("ledger", self.root)
        self.assertEqual((ledger.origin, ledger.path), ("project", ".sk8r/presets/ledger.toml"))
        self.assertEqual(ledger.label, "project preset ledger (.sk8r/presets/ledger.toml)")
        self.assertEqual(load_preset("django", self.root).origin, "project")
        self.assertEqual(load_preset("django").origin, "sk8r")
        self.assertEqual([p.name for p in load_presets(self.root)].count("django"), 1)
        self.assertIn("ledger", [match.preset.name for match in detect(self.root, load_presets(self.root))])
        code, out, err = run_cli("presets", "detect", "--project", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertIn("  ledger: match;", out)

    def test_invalid_or_misnamed_project_preset(self):
        (self.folder / "other.toml").write_text(PRESET.format(name="ledger", port="8000"), encoding="utf-8")
        with self.assertRaises(PresetError) as caught:
            load_preset("other", self.root)
        self.assertIn(".sk8r/presets/other.toml", str(caught.exception))

    def test_links_are_ignored(self):
        outside = self.tmp / "outside.toml"
        outside.write_text(PRESET.format(name="linked", port="8000"), encoding="utf-8")
        symlink_or_skip(self, self.folder / "linked.toml", outside)
        self.assertNotIn("linked", preset_names(self.root))

    def test_init_doctor_drift_and_replace(self):
        self.write_preset()
        code, out, err = run_cli("init", "--preset", "ledger", "--project", str(self.root), "--yes")
        self.assertEqual(code, 0, out + err)
        config = (self.root / "sk8r.toml").read_text(encoding="utf-8")
        self.assertIn("# Added by sk8r init --preset ledger\n", config)
        self.assertEqual(preset_drift(self.root, config), [])
        self.assertNotIn("preset-drift", self.codes())

        self.write_preset(port="8001")
        drift = preset_drift(self.root, config)
        self.assertEqual([(d.profile, d.preset, d.keys) for d in drift], [("dev", "ledger", ("tabs",))])
        finding = self.codes()["preset-drift"]
        self.assertEqual(finding["level"], "warn")
        self.assertIn(
            "profile dev differs from project preset ledger (.sk8r/presets/ledger.toml): tabs", finding["message"]
        )
        self.assertEqual(
            finding["fix"]["command"], ["sk8r", "init", "--preset", "ledger", "--replace", "dev", "--dry-run"]
        )

        # A project preset's profile is replaced after a change, with the diff shown first.
        code, out, err = run_cli(*finding["fix"]["command"][1:], "--project", str(self.root))
        self.assertEqual(code, 0, out + err)
        self.assertIn('+commands = [["python", "manage.py", "runserver", "8001"]]', out)
        self.assertEqual((self.root / "sk8r.toml").read_text(encoding="utf-8"), config)
        code, out, err = run_cli("init", "--preset", "ledger", "--replace", "dev", "--yes", "--project", str(self.root))
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("preset-drift", self.codes())

        (self.folder / "ledger.toml").write_text("preset_version = ", encoding="utf-8")
        self.assertEqual(self.codes()["preset-invalid"]["level"], "warn")

    def test_run_prefers_the_projects_own_preset(self):
        self.write_preset()
        (self.root / "manage.py").write_text("", encoding="utf-8")  # the shipped django preset matches too
        code, out, err = run_cli(
            "run", "--dry-run", "--json", "--t3", "off", "--no-setup", "--no-verify", "--project", str(self.root)
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["identified"]["preset"], "ledger")
        self.assertIn("Using project preset ledger (.sk8r/presets/ledger.toml); it also matches: django", err)

    def test_shipped_presets_are_never_compared(self):
        code, out, err = run_cli("init", "--preset", "django", "--project", str(self.root), "--yes")
        self.assertEqual(code, 0, out + err)
        self.write_preset()
        self.assertEqual(preset_drift(self.root, (self.root / "sk8r.toml").read_text(encoding="utf-8")), [])


class WorkspaceExpoTests(TempDirTestCase):
    def layout(self, *paths):
        root = init_repo(self.tmp / "repo")
        for relative in paths:
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("{}", encoding="utf-8")
        return root

    def expo(self, root):
        return next(m for m in detect(root, load_presets()) if m.preset.name == "django-expo")

    def test_app_inside_a_pnpm_workspace_is_a_full_match(self):
        root = self.layout(
            "backend/manage.py", "frontend/package.json", "frontend/pnpm-workspace.yaml", "frontend/apps/app/app.json"
        )
        match = self.expo(root)
        self.assertTrue(match.full, match.missing)
        self.assertIn("frontend/app.* | frontend/apps/*/app.*", match.found)

    def test_app_in_the_frontend_folder_still_matches(self):
        self.assertTrue(self.expo(self.layout("backend/manage.py", "frontend/package.json", "frontend/app.json")).full)

    def test_no_app_config_is_partial(self):
        match = self.expo(self.layout("backend/manage.py", "frontend/package.json", "frontend/apps/app/index.ts"))
        self.assertEqual(match.missing, ("frontend/app.* | frontend/apps/*/app.*",))
