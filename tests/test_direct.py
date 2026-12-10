"""Settings and reversal safety, using only disposable repositories."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from support import init_repo, run_cli

from sk8r import journal, t3settings, t3state
from sk8r.git import run_git
from sk8r.safewrite import SafeWriteError

SCRIPT = {"id": "sk8r-dev", "command": "sk8r start dev --tab backend --here"}
FOREIGN = {"id": "mine", "command": "echo hello"}


class DirectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = init_repo(Path(self.temp.name) / "repo")
        self.settings = Path(self.temp.name) / "settings.json"
        self.settings.write_bytes(b'{"favorites": [1]}')
        environment = patch.dict("os.environ", {"SK8R_DEFAULTS": str(Path(self.temp.name) / "user" / "defaults.toml")})
        environment.start()
        self.addCleanup(environment.stop)

    def backups(self):
        folder = t3state.backups_folder()
        return sorted(folder.iterdir()) if folder.exists() else []

    def apply(self, scripts=None):
        scripts = scripts if scripts is not None else [SCRIPT]
        old, new = t3settings.plan(self.settings, "project", scripts)
        if old != new:
            backup = t3settings.write(self.settings, old, new)
            journal.record(
                self.root, self.settings, "t3-entries", old, new, project="project", scripts=scripts, backup=backup
            )
        return old, new

    def undo(self, **kwargs):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return journal.undo(self.root, t3_settings=self.settings, **kwargs)

    def test_settings_format_backup_unchanged_and_roundtrip(self):
        original = self.settings.read_bytes()
        old, new = self.apply()
        self.assertEqual(new, json.dumps(json.loads(new), indent=2).encode())
        self.assertFalse(list(self.settings.parent.glob("*.bak-sk8r-*")))
        backups = self.backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), old)
        self.assertEqual(t3settings.plan(self.settings, "project", [SCRIPT]), (new, new))
        self.apply()
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual(self.undo(yes=True), 0)
        self.assertEqual(self.settings.read_bytes(), original)
        self.assertEqual(journal.read(self.root)[1], [])
        self.assertFalse(list((journal.location(self.root).parent / "journal").glob("*.bin")))

    def test_preserve_foreign_and_replace_import_renamed(self):
        renamed = {"id": "backend-lan", "command": "sk8r start dev lan --tab backend --here"}
        data = {
            "providerInstances": [1],
            "projectScriptOverrides": {"project": [FOREIGN, renamed, FOREIGN], "other": [renamed]},
            "projectSettingsOverrides": {
                "project": {"defaultModelSelection": "mine", "defaultProjectScripts": [renamed, FOREIGN]}
            },
        }
        self.settings.write_text(json.dumps(data), encoding="utf-8")
        original = self.settings.read_bytes()
        self.apply()
        updated = json.loads(self.settings.read_bytes())
        self.assertEqual(updated["projectScriptOverrides"]["project"], [FOREIGN, SCRIPT, FOREIGN])
        self.assertEqual(updated["projectScriptOverrides"]["other"], [renamed])
        self.assertEqual(updated["projectSettingsOverrides"]["project"]["defaultModelSelection"], "mine")
        self.assertEqual(updated["providerInstances"], [1])
        self.assertEqual(self.undo(yes=True), 0)
        self.assertEqual(self.settings.read_bytes(), original)

    def test_exclusive_backups_and_concurrent_refusal(self):
        old, new = t3settings.plan(self.settings, "project", [SCRIPT])
        first = t3settings.backup(self.settings, old)
        second = t3settings.backup(self.settings, old)
        self.assertNotEqual(first, second)
        self.settings.write_bytes(b"{}")
        with self.assertRaises(SafeWriteError):
            t3settings.write(self.settings, old, new)
        self.assertEqual(self.settings.read_bytes(), b"{}")

    def test_malformed_refused_without_backup(self):
        for raw in (b"{", b"[]", b'{"projectScriptOverrides": []}'):
            self.settings.write_bytes(raw)
            with self.assertRaises(ValueError):
                t3settings.plan(self.settings, "project", [SCRIPT])
            self.assertEqual(self.settings.read_bytes(), raw)
        self.assertFalse(self.backups())

    def test_whole_layout_is_checked_before_writing(self):
        for raw in (
            b'{"favorites": 1, "favorites": 2}',
            b'{"projectScriptOverrides": {"other": {}}}',
            b'{"projectSettingsOverrides": {"other": []}}',
            b'{"projectSettingsOverrides": {"other": {"defaultProjectScripts": "x"}}}',
        ):
            with self.subTest(raw=raw):
                self.settings.write_bytes(raw)
                with self.assertRaises(t3settings.SettingsError):
                    t3settings.plan(self.settings, "project", [SCRIPT])
                self.assertEqual(self.settings.read_bytes(), raw)
        self.assertFalse(self.backups())

    def test_undo_refuses_a_malformed_layout_before_changing_anything(self):
        self.apply()
        applied = json.loads(self.settings.read_bytes())
        for broken in ([], {"project": "not an object"}):
            with self.subTest(broken=broken):
                raw = json.dumps({**applied, "projectSettingsOverrides": broken}).encode("utf-8")
                self.settings.write_bytes(raw)
                self.assertEqual(self.undo(yes=True), 1)
                self.assertEqual(self.settings.read_bytes(), raw)
                self.assertEqual(len(journal.read(self.root)[1]), 1)

    def test_files_kinds_changed_and_appended(self):
        created = self.root / "created"
        modified = self.root / "modified"
        appended = self.root / "appended"
        modified.write_bytes(b"original")
        appended.write_bytes(b"prefix")
        for path, old, new in (
            (created, None, b"new"),
            (modified, b"original", b"new"),
            (appended, b"prefix", b"prefixTAIL"),
        ):
            journal.write_file(self.root, path, old, new, command="test")
        self.assertEqual([e["kind"] for e in journal.read(self.root)[1]], ["created", "modified", "appended"])
        modified.write_bytes(b"user edit")
        appended.write_bytes(b"edited prefixTAIL")
        self.assertEqual(self.undo(yes=True), 1)
        self.assertFalse(created.exists())
        self.assertEqual(modified.read_bytes(), b"user edit")
        self.assertEqual(appended.read_bytes(), b"edited prefix")
        self.assertEqual(len(journal.read(self.root)[1]), 1)

    def test_dry_run_and_confirmation(self):
        self.apply()
        raw = journal.location(self.root).read_bytes()
        settings = self.settings.read_bytes()
        self.assertEqual(self.undo(dry_run=True), 0)
        with patch("sys.stdin.isatty", return_value=False):
            self.assertEqual(self.undo(), 1)
        self.assertEqual(journal.location(self.root).read_bytes(), raw)
        self.assertEqual(self.settings.read_bytes(), settings)
        with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value="yes"):
            self.assertEqual(self.undo(), 0)

    def test_directories_only_recorded_and_inside(self):
        owned = self.root / ".venv"
        existing = self.root / "node_modules"
        outside = Path(self.temp.name) / ".venv"
        legacy = self.root / "old-cache"
        owned.mkdir()
        for path in (existing, outside, legacy):
            path.mkdir()
            (path / "file").write_bytes(b"x")
        journal.record(self.root, owned, "dir-created")
        journal.record(self.root, outside, "dir-created")
        journal.record(self.root, legacy, "dir-created")
        code, out, err = run_cli("undo", "--yes", "--project", str(self.root))
        self.assertEqual((code, err), (1, ""))
        self.assertIn(f"Left in place: {legacy}", out)
        self.assertIn("no fingerprint for this non-empty folder", out)
        self.assertIn(f"Reversed dir-created: {owned}", out)
        self.assertFalse(owned.exists())
        self.assertTrue(existing.exists())
        self.assertTrue(outside.exists())
        self.assertEqual((legacy / "file").read_bytes(), b"x")

    def test_setup_fingerprints_folders_after_all_entries_and_undo_preserves_edits(self):
        from sk8r.config import parse_config
        from sk8r.setup import setup_profile

        script = (
            "from pathlib import Path\n"
            "for name in ('edited', 'added', 'unchanged'):\n"
            "    folder = Path(name) / 'inside'\n"
            "    folder.mkdir(parents=True)\n"
            "    (folder / 'data').write_bytes(b'setup')\n"
        )
        config = parse_config(
            {
                "schema_version": 1,
                "project": {"name": "test"},
                "run": {
                    "dev": {
                        "tabs": [{"title": "test", "commands": [[sys.executable, "--version"]]}],
                        "setup": [
                            {"description": "create folders", "commands": [[sys.executable, "-c", script]]},
                            {
                                "description": "write another result in a setup folder",
                                "commands": [
                                    [
                                        sys.executable,
                                        "-c",
                                        "from pathlib import Path; Path('unchanged/later').write_bytes(b'setup')",
                                    ]
                                ],
                                "ready": ["unchanged/later"],
                            },
                        ],
                    }
                },
            },
            source=self.root / "sk8r.toml",
            root=self.root,
        )
        with redirect_stdout(io.StringIO()):
            self.assertEqual(setup_profile(config, "dev", yes=True), 0)
        entries = journal.read(self.root)[1]
        folders = [entry for entry in entries if entry["kind"] == "dir-created"]
        self.assertEqual({Path(entry["path"]).name for entry in folders}, {"edited", "added", "unchanged"})
        for entry in folders:
            self.assertRegex(entry["tree_sha256"], r"^[0-9a-f]{64}$")
        edited = self.root / "edited" / "inside" / "data"
        added = self.root / "added" / "notes.txt"
        edited.write_bytes(b"OWNER")
        added.write_bytes(b"My notes")

        code, out, err = run_cli("undo", "--yes", "--project", str(self.root))
        self.assertEqual((code, err), (1, ""))
        self.assertIn(f"Reversed dir-created: {self.root / 'unchanged'}", out)
        self.assertFalse((self.root / "unchanged").exists())
        for directory in ("edited", "added"):
            self.assertIn(
                f"Left in place: {self.root / directory} (dir-created). its contents changed after setup", out
            )
            self.assertIn("Delete it yourself if you don't need what is inside", out)
        self.assertEqual(edited.read_bytes(), b"OWNER")
        self.assertEqual(added.read_bytes(), b"My notes")
        self.assertEqual({Path(entry["path"]).name for entry in journal.read(self.root)[1]}, {"edited", "added"})

    def test_undo_fingerprinted_folder_does_not_follow_nested_links(self):
        from support import symlink_or_skip

        folder = self.root / "generated"
        folder.mkdir()
        outside = self.root.parent / "outside.txt"
        outside.write_bytes(b"old")
        symlink_or_skip(self, folder / "link", outside, directory=False)
        journal.record(self.root, folder, "dir-created", tree_sha256=journal.directory_fingerprint(folder))
        outside.write_bytes(b"later edit through a separate path")
        self.assertEqual(self.undo(yes=True), 0)
        self.assertFalse(folder.exists())
        self.assertEqual(outside.read_bytes(), b"later edit through a separate path")

    def test_settings_edited_owned_entries_skip(self):
        self.apply()
        data = json.loads(self.settings.read_bytes())
        data["projectScriptOverrides"]["project"][0]["command"] = "user edit"
        self.settings.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.undo(yes=True), 1)
        self.assertEqual(json.loads(self.settings.read_bytes()), data)

    def test_settings_removed_owned_entries_skip(self):
        self.apply()
        data = json.loads(self.settings.read_bytes())
        data["projectScriptOverrides"]["project"] = []
        current = json.dumps(data).encode()
        self.settings.write_bytes(current)
        self.assertEqual(self.undo(yes=True), 1)
        self.assertEqual(self.settings.read_bytes(), current)

    def test_settings_environment_and_real_home_guard(self):
        with patch.dict("os.environ", {"SK8R_T3_SETTINGS": str(self.settings)}):
            self.assertEqual(t3settings.settings_path(), self.settings)
        with self.assertRaises(AssertionError):
            t3settings.settings_path(Path.home() / ".t3/userdata/settings.json")

    def test_full_run_setup_undo_roundtrip(self):
        run_git(
            ["-c", "user.name=Test", "-c", "user.email=test@example.com", "commit", "--allow-empty", "-m", "fixture"],
            self.root,
        )
        config = self.root / "sk8r.toml"
        # A tiny portable command creates a dependency folder without installing anything.
        text = (
            'schema_version = 1\n[project]\nname = "test"\n[[run.dev.tabs]]\ntitle = "test"\ncommands = '
            + json.dumps([[sys.executable, "--version"]])
            + '\n[[run.dev.setup]]\ndescription = "tiny"\ncommands = '
            + json.dumps(
                [
                    [
                        sys.executable,
                        "-c",
                        "from pathlib import Path; Path('.venv').mkdir(); Path('pnpm-lock.yaml').write_bytes(b'lock'); Path('cache').mkdir()",
                    ]
                ]
            )
            + "\n"
        )
        config.write_text(text, encoding="utf-8")
        original = config.read_bytes()
        imported = {"id": "backend", "command": "sk8r start dev --tab backend --here"}
        self.settings.write_bytes(
            json.dumps(
                {
                    "projectScriptOverrides": {"project": [FOREIGN, imported]},
                    "projectSettingsOverrides": {"project": {"defaultProjectScripts": [imported, FOREIGN]}},
                },
                separators=(",", ":"),
            ).encode()
        )
        settings = self.settings.read_bytes()
        code, out, err = run_cli(
            "run",
            "--no-setup",
            "--no-env",
            "--no-verify",
            "--project",
            str(self.root),
            "--yes",
            "--t3-project",
            "project",
            "--t3-settings",
            str(self.settings),
            "--json",
        )
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["t3_settings"]["status"], "written")
        code, out, err = run_cli("setup", "dev", "--project", str(self.root), "--yes")
        self.assertEqual(code, 0, out + err)
        self.assertTrue((self.root / ".venv").exists())
        self.assertEqual(self.undo(yes=True), 0)
        self.assertEqual(config.read_bytes(), original)
        self.assertEqual(self.settings.read_bytes(), settings)
        self.assertFalse((self.root / "t3.json").exists())
        self.assertFalse((self.root / ".venv").exists())
        self.assertFalse((self.root / "pnpm-lock.yaml").exists())
        self.assertFalse((self.root / "cache").exists())
        code, out, err = run_cli(
            "run",
            "--no-setup",
            "--no-env",
            "--no-verify",
            "--project",
            str(self.root),
            "--yes",
            "--json",
            "--t3-settings",
            str(self.settings),
        )
        self.assertEqual(code, 0, out + err)
        # The first run remembered the T3 project, so a later run needs no --t3-project (D20).
        data = json.loads(out)
        self.assertEqual((data["t3_mode"], data["t3_project_source"]), ("settings", "remembered"))
        self.assertEqual(data["t3_settings"]["project"], "project")
        self.assertFalse((self.root / "t3.json").exists())
        t3state.projects_path().unlink()
        code, out, err = run_cli(
            "run", "--no-setup", "--no-env", "--no-verify", "--project", str(self.root), "--dry-run", "--json"
        )
        self.assertEqual(code, 0, out + err)
        data = json.loads(out)
        self.assertEqual((data["t3_mode"], data["t3_settings"]["status"]), ("file", "skipped"))

    def test_init_and_replace_journal_roundtrip(self):
        from sk8r.init import plan_init, plan_replace, write_plan
        from sk8r.presets import load_preset

        preset = load_preset("django-vite")
        write_plan(plan_init(self.root, preset, {"python": "plain"}))
        initial = (self.root / "sk8r.toml").read_bytes()
        write_plan(plan_replace(self.root, preset, {"python": "venv"}, {}, "dev"))
        self.assertEqual(journal.read(self.root)[1][-1]["kind"], "modified")
        self.assertEqual(self.undo(dry_run=True), 0)
        self.assertNotEqual((self.root / "sk8r.toml").read_bytes(), initial)
        self.assertEqual(self.undo(yes=True), 0)
        self.assertFalse((self.root / "sk8r.toml").exists())

    def test_setup_keeps_existing_folders_and_failed_setup_is_reversible(self):
        from sk8r.config import parse_config
        from sk8r.setup import setup_profile

        existing = self.root / "node_modules"
        existing.mkdir()
        config = parse_config(
            {
                "schema_version": 1,
                "project": {"name": "test"},
                "run": {
                    "dev": {
                        "tabs": [{"title": "test", "commands": [[sys.executable, "--version"]]}],
                        "setup": [
                            {
                                "description": "fails",
                                "commands": [
                                    [
                                        sys.executable,
                                        "-c",
                                        "from pathlib import Path; Path('.venv').mkdir(); raise SystemExit(1)",
                                    ]
                                ],
                            }
                        ],
                    }
                },
            },
            source=self.root / "sk8r.toml",
            root=self.root,
        )
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(setup_profile(config, "dev", yes=True), 1)
        self.assertEqual([e["kind"] for e in journal.read(self.root)[1]], ["dir-created"])
        self.assertEqual(self.undo(yes=True), 0)
        self.assertFalse((self.root / ".venv").exists())
        self.assertTrue(existing.exists())

    def test_symlink_directory_is_refused(self):
        from support import symlink_or_skip

        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        link = self.root / ".venv"
        symlink_or_skip(self, link, outside)
        journal.record(self.root, link, "dir-created")
        self.assertEqual(self.undo(yes=True), 1)
        self.assertTrue(link.is_symlink())
        self.assertTrue(outside.exists())

    def test_undo_preserves_new_foreign_settings_and_other_projects(self):
        self.apply()
        data = json.loads(self.settings.read_bytes())
        data["projectScriptOverrides"]["project"].append(FOREIGN)
        data["projectScriptOverrides"]["other"] = [SCRIPT]
        data["favorites"] = ["new"]
        self.settings.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.undo(yes=True), 0)
        current = json.loads(self.settings.read_bytes())
        self.assertEqual(current["favorites"], ["new"])
        self.assertEqual(current["projectScriptOverrides"], {"project": [FOREIGN], "other": [SCRIPT]})

    def test_new_settings_file_is_removed_on_undo(self):
        self.settings.unlink()
        self.apply()
        self.assertEqual(self.undo(yes=True), 0)
        self.assertFalse(self.settings.exists())

    def test_newline_and_malformed_undo(self):
        self.settings.write_bytes(b"{}\n")
        old, new = self.apply()
        self.assertTrue(new.endswith(b"\n"))
        self.settings.write_bytes(b"[]")
        self.assertEqual(self.undo(yes=True), 1)
        self.assertEqual(self.settings.read_bytes(), b"[]")
        self.assertEqual(len(journal.read(self.root)[1]), 1)
        self.assertEqual(old, b"{}\n")

    def test_undo_skips_older_changes_to_an_edited_file(self):
        path = self.root / "plan.md"
        journal.write_file(self.root, path, None, b"first setup", command="test")
        journal.write_file(self.root, path, b"first setup", b"second setup", command="test")
        path.write_bytes(b"first setup")
        before = journal.location(self.root).read_bytes()

        for _ in range(2):
            code, out, err = run_cli("undo", "--yes", "--project", str(self.root))
            self.assertEqual((code, err), (1, ""))
            self.assertIn("A newer overlapping change could not be reversed.", out)
            self.assertIn("It left 2 in place.", out)
            self.assertEqual(path.read_bytes(), b"first setup")
            self.assertEqual(journal.location(self.root).read_bytes(), before)

    def test_undo_skips_a_folder_containing_a_file_it_left_in_place(self):
        folder = self.root / "generated"
        folder.mkdir()
        edited = folder / "notes.txt"
        edited.write_bytes(b"original")
        journal.record(self.root, folder, "dir-created", tree_sha256=journal.directory_fingerprint(folder))
        journal.write_file(self.root, edited, b"original", b"later setup", command="test")
        edited.write_bytes(b"original")

        code, out, err = run_cli("undo", "--yes", "--project", str(self.root))
        self.assertEqual((code, err), (1, ""))
        self.assertIn(f"Left in place: {folder} (dir-created). A newer overlapping change", out)
        self.assertEqual(edited.read_bytes(), b"original")
        self.assertEqual(len(journal.read(self.root)[1]), 2)
