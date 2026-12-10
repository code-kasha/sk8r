"""sk8r's footprint in T3's settings stays small and removable (D20)."""

import json
import os
from pathlib import Path
from unittest.mock import patch

from support import TempDirTestCase, init_repo, run_cli

from sk8r import t3settings, t3state
from sk8r.git import run_git

FOREIGN = {"id": "mine", "command": "echo hello"}


def button(name: str) -> dict:
    return {"id": f"sk8r-dev-{name}", "command": f"sk8r start dev --tab {name} --here"}


def commit(root: Path) -> None:
    run_git(["-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "--allow-empty", "-m", "x"], root)


class T3StateTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.settings = self.tmp / "t3" / "settings.json"
        environment = patch.dict(
            os.environ,
            {"SK8R_DEFAULTS": str(self.tmp / "user" / "defaults.toml"), "SK8R_T3_SETTINGS": str(self.settings)},
        )
        environment.start()
        self.addCleanup(environment.stop)
        self.settings.parent.mkdir()

    def repo(self, name: str) -> Path:
        root = init_repo(self.tmp / name)
        (root / "sk8r.toml").write_text('schema_version = 1\n[project]\nname = "x"\n', encoding="utf-8")
        commit(root)
        return root

    def write_settings(self, data: dict) -> bytes:
        raw = (json.dumps(data, indent=2) + "\n").encode("utf-8")
        self.settings.write_bytes(raw)
        return raw

    def test_backups_live_in_sk8r_folder_and_keep_three(self):
        saved = []
        for index in range(5):
            with patch("sk8r.t3state.datetime") as clock:
                clock.now.return_value.strftime.return_value = f"20261119-00000{index}"
                saved.append(Path(t3state.backup(f"version {index}".encode()) or ""))
        kept = sorted(t3state.backups_folder().iterdir())
        self.assertEqual([p.read_bytes() for p in kept], [b"version 2", b"version 3", b"version 4"])
        self.assertEqual(saved[-1].parent, t3state.backups_folder())
        self.assertIsNone(t3state.backup(None))
        (t3state.backups_folder() / "notes.txt").write_text("mine", encoding="utf-8")
        t3state.backup(b"version 5")
        self.assertTrue((t3state.backups_folder() / "notes.txt").exists())
        self.assertFalse(list(self.settings.parent.iterdir()))

    def test_remembered_per_repository_shared_by_worktrees(self):
        root = self.repo("app")
        self.assertIsNone(t3state.remembered(root))
        t3state.remember(root, "first")
        worktree = self.tmp / "app-worktree"
        run_git(["worktree", "add", "-q", str(worktree)], root)
        self.assertEqual(t3state.remembered(worktree), "first")
        before = t3state.projects_path().read_bytes()
        t3state.remember(worktree, "first")
        self.assertEqual(t3state.projects_path().read_bytes(), before)
        t3state.remember(root, "second")
        entry = next(iter(json.loads(t3state.projects_path().read_bytes())["repositories"].values()))
        self.assertEqual((entry["project"], entry["earlier"]), ("second", ["first"]))
        t3state.projects_path().write_text("{", encoding="utf-8")
        with self.assertRaises(t3state.T3StateError):
            t3state.remembered(root)

    def test_settings_write_changes_only_the_projects_own_buttons(self):
        original = self.write_settings(
            {
                "favorites": [1],
                "providerInstances": {"x": {"y": 2}},
                "projectScriptOverrides": {"other": [FOREIGN, button("web")], "p": [FOREIGN]},
                "projectSettingsOverrides": {
                    "other": {"defaultModelSelection": "kept", "defaultProjectScripts": [button("web")]},
                    "p": {"defaultModelSelection": "kept", "defaultProjectScripts": [FOREIGN]},
                },
            }
        )
        old, new = t3settings.plan(self.settings, "p", [button("app")])
        self.assertEqual(old, original)
        changed = json.loads(new)
        self.assertEqual(changed["projectScriptOverrides"]["p"], [FOREIGN, button("app")])
        self.assertEqual(t3state.without_buttons(changed, {"p"}), json.loads(original))
        self.assertEqual(
            (json.dumps(t3state.without_buttons(changed, {"p"}), indent=2) + "\n").encode("utf-8"), original
        )

    def test_survey_and_clean(self):
        alive = self.repo("alive")
        gone = self.repo("gone")
        t3state.remember(alive, "old-id")
        t3state.remember(alive, "live")
        t3state.remember(gone, "lost")
        (gone / "sk8r.toml").unlink()  # a repository whose sk8r set-up is gone
        original = {
            "favorites": [1],
            "projectScriptOverrides": {
                "live": [FOREIGN, button("a")],
                "lost": [FOREIGN, button("b")],
                "old-id": [button("c")],
                "unknown": [button("d")],
                "foreign-only": [FOREIGN],
            },
            "projectSettingsOverrides": {
                "live": {"defaultProjectScripts": [button("a"), FOREIGN]},
                "lost": {"defaultModelSelection": "m", "defaultProjectScripts": [button("b")]},
                "old-id": {"defaultProjectScripts": [button("c")]},
                "unknown": {"defaultProjectScripts": [button("d")]},
            },
        }
        raw = self.write_settings(original)
        stale = self.settings.with_name("settings.json.bak-sk8r-20261115-164655")
        stale.write_bytes(b"{}")
        mine = self.settings.with_name("settings.json.bak-gate-20260923")
        mine.write_bytes(b"{}")

        found = t3state.survey(self.settings)
        self.assertEqual(
            [(x.project, x.buttons) for x in found.leftovers], [("lost", 1), ("old-id", 1)], found.leftovers
        )
        self.assertEqual([x.project for x in found.unrecorded], ["unknown"])
        self.assertEqual(found.in_use, ("live",))
        self.assertEqual(found.old_backups, (stale,))

        findings = json.loads(run_cli("doctor", "--json", "--project", str(alive))[1])["findings"]
        leftover = [f for f in findings if f["code"] == "t3-leftovers"]
        self.assertEqual(len(leftover), 1, findings)
        self.assertIn("2 T3 project(s)", leftover[0]["message"])
        self.assertIn("1 old sk8r backup file(s)", leftover[0]["message"])

        code, out, err = run_cli("t3", "clean", "--t3-settings", str(self.settings), "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertIn("Remove 1 sk8r button(s) from T3 project lost: its repository or sk8r.toml is gone.", out)
        self.assertIn("Remove 1 sk8r button(s) from T3 project old-id: replaced by T3 project live.", out)
        self.assertIn("Kept: T3 project unknown has 1 sk8r button(s)", out)
        self.assertEqual(self.settings.read_bytes(), raw)
        self.assertTrue(stale.exists())

        with patch("sys.stdin.isatty", return_value=False):
            self.assertEqual(run_cli("t3", "clean", "--t3-settings", str(self.settings))[0], 1)
        self.assertEqual(self.settings.read_bytes(), raw)

        code, out, err = run_cli("t3", "clean", "--t3-settings", str(self.settings), "--yes")
        self.assertEqual(code, 0, err)
        cleaned = json.loads(self.settings.read_bytes())
        self.assertEqual(cleaned["favorites"], [1])
        self.assertEqual(cleaned["projectScriptOverrides"]["live"], [FOREIGN, button("a")])
        self.assertEqual(cleaned["projectScriptOverrides"]["lost"], [FOREIGN])
        self.assertEqual(cleaned["projectSettingsOverrides"]["lost"], {"defaultModelSelection": "m"})
        self.assertNotIn("old-id", cleaned["projectScriptOverrides"])
        self.assertNotIn("old-id", cleaned["projectSettingsOverrides"])
        self.assertEqual(cleaned["projectScriptOverrides"]["unknown"], [button("d")])
        self.assertEqual(cleaned["projectScriptOverrides"]["foreign-only"], [FOREIGN])
        self.assertFalse(stale.exists())
        self.assertTrue(mine.exists())
        self.assertEqual([p.read_bytes() for p in t3state.backups_folder().iterdir()], [raw])
        self.assertEqual(t3state.remembered(alive), "live")
        repositories = json.loads(t3state.projects_path().read_bytes())["repositories"]
        self.assertEqual([e["earlier"] for e in repositories.values()], [[]])

        code, out, _ = run_cli("t3", "clean", "--t3-settings", str(self.settings), "--yes")
        self.assertIn("Nothing to clean.", out)
        code, out, err = run_cli("t3", "clean", "--t3-settings", str(self.settings), "--yes", "--project", "unknown")
        self.assertEqual(code, 0, err)
        cleaned = json.loads(self.settings.read_bytes())
        self.assertNotIn("unknown", cleaned["projectScriptOverrides"])
        self.assertNotIn("unknown", cleaned["projectSettingsOverrides"])

    def test_clean_refuses_an_unknown_layout_and_doctor_says_so(self):
        root = self.repo("alive")
        raw = self.write_settings(
            {
                "projectScriptOverrides": {"named": [FOREIGN, button("a")]},
                "projectSettingsOverrides": {"named": {"defaultProjectScripts": "not a list"}},
            }
        )
        with self.assertRaises(t3settings.SettingsError):
            t3state.clean(self.settings, ["named"], yes=True)
        self.assertEqual(self.settings.read_bytes(), raw)
        _, out, _ = run_cli("doctor", "--json", "--project", str(root))
        finding = next(f for f in json.loads(out)["findings"] if f["code"] == "t3-settings-invalid")
        self.assertIn("projectSettingsOverrides.named.defaultProjectScripts must be a list", finding["message"])

    def test_no_t3_settings_file_is_quiet(self):
        root = self.repo("app")
        self.assertEqual(run_cli("t3", "clean", "--t3-settings", str(self.settings), "--yes")[0], 0)
        findings = json.loads(run_cli("doctor", "--json", "--project", str(root))[1])["findings"]
        self.assertNotIn("t3-leftovers", [f["code"] for f in findings])
        self.assertFalse(self.settings.exists())
