"""Named folders, checkpoints and the backup gate (Phase 8, Step 8.3)."""

import json
import os
import subprocess
from pathlib import Path
from unittest import mock

from support import TempDirTestCase, init_repo, run_cli, symlink_or_skip, write_config

from sk8r import checkpoint as cp
from sk8r.config import ConfigError, load_config, parse_size
from sk8r.defaults import OVERRIDE
from sk8r.doctor import diagnose


def posix(path: Path) -> str:
    return path.as_posix()


class CheckpointTestCase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "lab")
        for args in (("config", "user.name", "T"), ("config", "user.email", "t@example.invalid")):
            subprocess.run(["git", *args], cwd=self.root, check=True)
        self.saves = self.tmp / "outside" / "saves"
        self.settings = self.tmp / "outside" / "settings"
        self.game = self.tmp / "outside" / "game"
        self.store = self.tmp / "checkpoints"
        (self.saves / "ManualSave-5").mkdir(parents=True)
        (self.saves / "ManualSave-5" / "sav.dat").write_bytes(b"save-32")
        self.settings.mkdir(parents=True)
        (self.settings / "UserSettings.json").write_text('{"fov": 80}', encoding="utf-8")
        (self.game / "archive" / "pc" / "mod").mkdir(parents=True)
        (self.game / "archive" / "pc" / "mod" / "a.archive").write_bytes(b"mod-a")
        (self.game / "archive" / "pc" / "mod" / "skip.log").write_bytes(b"log")
        (self.game / "bin").mkdir()
        (self.game / "bin" / "game.exe").write_bytes(b"x" * 5000)
        self.configure()
        defaults = self.tmp / "defaults.toml"
        token = OVERRIDE.set(defaults)
        self.addCleanup(OVERRIDE.reset, token)

    def configure(self, extra: str = "", game: str = "") -> None:
        write_config(
            self.root,
            'schema_version = 1\n\n[project]\nname = "lab"\nkind = "general"\n\n'
            f'[folders.saves]\npath = "{posix(self.saves)}"\nholds = "Save slots"\n\n'
            f'[folders.settings]\npath = "{posix(self.settings)}"\n\n'
            f'[folders.game-mods]\npath = "{posix(self.game)}"\ninclude = ["archive/pc/mod/**"]\n'
            f'exclude = ["**/*.log"]\n{game}\n'
            f'[checkpoints]\ndir = "{posix(self.store)}"\n{extra}',
        )

    def config(self):
        return load_config(self.root)

    def cli(self, *args):
        return run_cli("checkpoint", *args, "--project", str(self.root))

    def save(self, label="baseline", *args):
        return self.cli("save", label, "--yes", *args)


class ConfigTests(CheckpointTestCase):
    def test_folders_parse(self):
        config = self.config()
        self.assertEqual(list(config.folders), ["saves", "settings", "game-mods"])
        mods = config.folders["game-mods"]
        self.assertEqual(mods.include, ("archive/pc/mod/**",))
        self.assertEqual(mods.exclude, ("**/*.log",))
        self.assertEqual(mods.max_size, 2_000_000_000)
        self.assertEqual(config.folders["saves"].holds, "Save slots")
        self.assertEqual(config.checkpoints_dir, posix(self.store))
        self.assertEqual(parse_size("5 GB"), 5_000_000_000)
        self.assertEqual(parse_size("1.5mb"), 1_500_000)
        self.assertIsNone(parse_size("lots"))

    def test_invalid_folders(self):
        cases = (
            ('[folders.a]\nbase = "steam"\npath = "x"\n', "folders.a.base"),
            ('[folders.a]\npath = "relative/only"\n', "folders.a.path"),
            ('[folders.a]\nbase = "home"\npath = "../escape"\n', "folders.a.path"),
            ('[folders.a]\nbase = "home"\npath = "x"\nmax_size = "huge"\n', "folders.a.max_size"),
            ('[folders.a]\nbase = "home"\npath = "x"\ninclude = ["../x"]\n', "folders.a.include"),
            ('[folders.a]\nbase = "home"\npath = "x"\nspeed = 1\n', "folders.a.speed"),
            ('[folders.a]\nbase = "home"\n', "folders.a.path"),
            ('[checkpoints]\ndir = "relative"\n', "checkpoints.dir"),
        )
        for text, where in cases:
            with self.subTest(where=where, text=text):
                write_config(self.root, f'schema_version = 1\n\n[project]\nname = "lab"\n\n{text}')
                with self.assertRaises(ConfigError) as caught:
                    load_config(self.root)
                self.assertIn(where, caught.exception.describe())

    def test_bases_and_overrides(self):
        bases: dict[str, Path | None] = dict.fromkeys(("home", "documents", "appdata", "localappdata", "saved_games"))
        bases["saved_games"] = self.tmp / "outside"
        write_config(
            self.root,
            'schema_version = 1\n\n[project]\nname = "lab"\n\n'
            '[folders.saves]\nbase = "saved_games"\npath = "saves"\n\n'
            '[folders.docs]\nbase = "documents"\npath = "x"\n\n'
            f'[folders.settings]\npath = "{posix(self.tmp / "elsewhere")}"\n',
        )
        (self.tmp / "defaults.toml").write_text(
            f'schema_version = 1\n\n[folders.lab.settings]\npath = "{posix(self.settings)}"\n', encoding="utf-8"
        )
        with mock.patch.object(cp, "base_dirs", return_value=bases):
            found = {r.spec.name: r for r in cp.resolve_folders(self.root, self.config())}
        self.assertEqual(found["saves"].path, self.saves)
        self.assertIsNone(found["saves"].problem)
        self.assertIn("does not exist on this platform", found["docs"].problem or "")
        self.assertEqual(found["settings"].path, self.settings)
        self.assertTrue(found["settings"].source.endswith("defaults.toml"))

    def test_refused_locations(self):
        cases = {
            "home": Path.home(),
            "root": Path(self.tmp.anchor),
            "project": self.root / "inside",
            "contains project": self.tmp,
            "missing": self.tmp / "nowhere",
        }
        (self.root / "inside").mkdir()
        for label, path in cases.items():
            with self.subTest(label=label):
                write_config(
                    self.root,
                    f'schema_version = 1\n\n[project]\nname = "lab"\n\n[folders.a]\npath = "{posix(path)}"\n',
                )
                (folder,) = cp.resolve_folders(self.root, self.config())
                self.assertIsNotNone(folder.problem)

    def test_checkpoint_dir_rules(self):
        self.configure()
        self.assertEqual(cp.checkpoints_dir(self.root, self.config()), self.store)
        for bad in (self.root / "backups", self.saves / "backups"):
            with self.subTest(bad=bad):
                text = (self.root / "sk8r.toml").read_text(encoding="utf-8")
                write_config(self.root, text.replace(posix(self.store), posix(bad)))
                with self.assertRaises(cp.CheckpointError):
                    cp.checkpoints_dir(self.root, self.config())
                self.configure()
        write_config(self.root, 'schema_version = 1\n\n[project]\nname = "lab"\n')
        self.assertEqual(cp.checkpoints_dir(self.root, self.config()), self.tmp / "checkpoints" / "lab")


class SaveTests(CheckpointTestCase):
    def test_dry_run_copies_nothing(self):
        code, out, _ = self.cli("save", "baseline", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("game-mods: 1 files", out)  # the .log and bin/ are not covered
        self.assertFalse(self.store.exists())
        with mock.patch("sys.stdin.isatty", return_value=False):
            self.assertEqual(self.cli("save", "baseline")[0], 1)
        self.assertFalse(self.store.exists())

    def test_save_copies_checks_and_records(self):
        code, out, _ = self.save("baseline", "--note", "level 32")
        self.assertEqual(code, 0, out)
        self.assertIn("Reliable", out)
        (made,) = self.store.iterdir()
        self.assertTrue(made.name.endswith("-baseline"))
        data = json.loads((made / "checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(data["note"], "level 32")
        self.assertEqual(data["kind"], "user")
        self.assertEqual(
            sorted((e["folder"], e["path"]) for e in data["entries"]),
            [
                ("game-mods", "archive/pc/mod/a.archive"),
                ("saves", "ManualSave-5/sav.dat"),
                ("settings", "UserSettings.json"),
            ],
        )
        copy = made / "folders" / "saves" / "ManualSave-5" / "sav.dat"
        self.assertEqual(copy.read_bytes(), b"save-32")
        source = self.saves / "ManualSave-5" / "sav.dat"
        self.assertEqual(copy.stat().st_mtime_ns, source.stat().st_mtime_ns)
        readme = (made / "README.md").read_text(encoding="utf-8")
        self.assertIn("Private", readme)
        self.assertIn(
            "Ask your AI to show which files it would copy back from `folders/<name>/` "
            "and approve the plan before it copies them.\n\n"
            "If neither sk8r nor an AI is available, close the programs that use the folder and back up what is there now.\n"
            "Copy the files from `folders/<name>/` back into the folder they came from.",
            readme,
        )
        self.assertEqual(cp.verify(cp.read_checkpoint(made)), [])
        self.assertEqual(source.read_bytes(), b"save-32")  # the live folder is untouched

    def test_refusals_before_copying(self):
        self.assertEqual(self.cli("save", "bad label", "--yes")[0], 1)
        self.configure(game='max_size = "3 B"')
        code, _, err = self.save()
        self.assertEqual(code, 1)
        self.assertIn("over its max_size", err)
        self.configure()
        (self.settings / "UserSettings.json").unlink()
        code, _, err = self.save()
        self.assertEqual(code, 1)
        self.assertIn("cover no files", err)
        self.assertFalse(self.store.exists())
        code, _, err = self.cli("save", "x", "--folder", "nope", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("no folder 'nope'", err)

    def test_one_folder_only(self):
        self.assertEqual(self.save("saves-only", "--folder", "saves")[0], 0)
        (made,) = self.store.iterdir()
        self.assertEqual(list(json.loads((made / "checkpoint.json").read_text())["folders"]), ["saves"])

    def test_locked_file_makes_it_incomplete(self):
        real = cp._open_source

        def locked(path):
            if path.name == "sav.dat":
                raise PermissionError(13, "The process cannot access the file", str(path))
            return real(path)

        with mock.patch.object(cp, "_open_source", side_effect=locked):
            code, out, _ = self.save()
        self.assertEqual(code, 1)
        self.assertIn("NOT reliable", out)
        self.assertIn("locked", out)
        (made,) = self.store.iterdir()
        checkpoint = cp.read_checkpoint(made)
        self.assertFalse(checkpoint.complete)
        self.assertEqual(checkpoint.data["folders"]["saves"]["status"], "incomplete")
        self.assertFalse(cp.protection(self.root, self.config()).protected)

    def test_file_changing_while_copied(self):
        real = cp._open_source

        class Growing:
            def __init__(self, path):
                self.handle = real(path)
                self.path = path

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.handle.close()

            def read(self, size):
                chunk = self.handle.read(size)
                if not chunk:
                    with self.path.open("ab") as more:
                        more.write(b"!")
                return chunk

        def opener(path):
            return Growing(path) if path.name == "UserSettings.json" else real(path)

        with mock.patch.object(cp, "_open_source", side_effect=opener):
            code, out, _ = self.save()
        self.assertEqual(code, 1)
        self.assertIn("changed while it was copied", out)

    def test_links_are_recorded_not_followed(self):
        target = self.tmp / "secret"
        target.mkdir()
        (target / "private.txt").write_text("no", encoding="utf-8")
        symlink_or_skip(self, self.saves / "linked", target)
        self.assertEqual(self.save()[0], 0)
        (made,) = self.store.iterdir()
        data = json.loads((made / "checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(data["folders"]["saves"]["links"], ["linked"])
        self.assertFalse((made / "folders" / "saves" / "linked").exists())


class VerifyAndGuardTests(CheckpointTestCase):
    def test_verify_catches_damage(self):
        self.assertEqual(self.save()[0], 0)
        (made,) = self.store.iterdir()
        copy = made / "folders" / "settings" / "UserSettings.json"
        self.assertEqual(self.cli("verify", "baseline")[0], 0)
        copy.write_text('{"fov": 90}', encoding="utf-8")  # same size, different content
        self.assertEqual(self.cli("verify", "baseline", "--quick")[0], 0)
        code, out, _ = self.cli("verify", "--latest")
        self.assertEqual(code, 1)
        self.assertIn("SHA-256 differs", out)
        copy.unlink()
        self.assertIn("missing", self.cli("verify", "baseline", "--quick")[1])
        (made / "folders" / "settings" / "extra.txt").write_text("x", encoding="utf-8")
        self.assertIn("not listed", self.cli("verify", "baseline")[1])

    def test_guard_follows_the_live_state(self):
        code, out, _ = self.cli("guard")
        self.assertEqual(code, 1)
        self.assertIn("Do not change these folders", out)
        self.assertEqual(self.save()[0], 0)
        code, out, _ = self.cli("guard", "--json")
        self.assertEqual(code, 0)
        state = json.loads(out)
        self.assertTrue(state["protected"] and state["current"])
        (self.settings / "UserSettings.json").write_text('{"fov": 100}', encoding="utf-8")
        (self.saves / "ManualSave-6").mkdir()
        (self.saves / "ManualSave-6" / "sav.dat").write_bytes(b"new")
        code, out, _ = self.cli("guard")
        self.assertEqual(code, 1)
        self.assertIn("changed since", out)
        self.assertIn("1 new", out)
        self.assertEqual(self.cli("guard", "--folder", "game-mods")[0], 0)
        self.assertEqual(self.save("after-change")[0], 0)
        self.assertEqual(self.cli("guard")[0], 0)

    def test_guard_skips_a_damaged_checkpoint(self):
        self.assertEqual(self.save("first")[0], 0)
        with mock.patch.object(cp, "datetime") as clock:
            from datetime import UTC, datetime

            clock.now.return_value = datetime(2099, 1, 1, tzinfo=UTC)
            self.assertEqual(self.save("second")[0], 0)
        newest = next(p for p in self.store.iterdir() if p.name.endswith("-second"))
        (newest / "folders" / "saves" / "ManualSave-5" / "sav.dat").write_bytes(b"tampered")
        state = cp.protection(self.root, self.config())
        self.assertTrue(state.protected)
        saves = next(f for f in state.folders if f.name == "saves")
        self.assertTrue(saves.checkpoint and saves.checkpoint.endswith("-first"))
        for folder in self.store.iterdir():
            (folder / "folders" / "saves" / "ManualSave-5" / "sav.dat").write_bytes(b"tampered")
        self.assertFalse(cp.protection(self.root, self.config()).protected)

    def test_list_and_partial(self):
        self.assertEqual(self.save()[0], 0)
        (self.store / "20990101T000000Z-broken.partial").mkdir()
        code, out, _ = self.cli("list", "--json")
        self.assertEqual(code, 0)
        rows = json.loads(out)["checkpoints"]
        self.assertEqual([(r["label"], r["reliable"]) for r in rows], [("baseline", True)])
        self.assertIn("unfinished", self.cli("list")[1])

    def test_status_doctor_and_pack(self):
        codes = [f.code for f in diagnose(self.root).findings]
        self.assertIn("backup-missing", codes)
        self.assertEqual(self.save()[0], 0)
        codes = [f.code for f in diagnose(self.root).findings]
        self.assertIn("backup-ready", codes)
        (self.settings / "UserSettings.json").write_text("{}", encoding="utf-8")
        self.assertIn("backup-stale", [f.code for f in diagnose(self.root).findings])
        os.rename(self.saves, self.tmp / "moved")
        self.assertIn("folder-missing", [f.code for f in diagnose(self.root).findings])
        os.rename(self.tmp / "moved", self.saves)
        subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/main"], cwd=self.root, check=True)
        (self.root / "TODO.md").write_text("## Phase 1: Start\n\n- [ ] One\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=self.root, check=True)
        code, out, _ = run_cli("status", "--project", str(self.root))
        self.assertEqual(code, 0)
        self.assertIn("Protection: protected", out)
        self.assertIn("changed since: settings", out)
        code, out, _ = run_cli("status", "--json", "--project", str(self.root))
        self.assertFalse(json.loads(out)["protection"]["current"])
        (self.root / "docs").mkdir()
        (self.root / "docs" / "context-pack.md").write_text(
            "# Pack\n\n<!-- context-pack:auto:start -->\n<!-- context-pack:auto:end -->\n", encoding="utf-8"
        )
        self.assertEqual(run_cli("pack", "--project", str(self.root))[0], 0)
        pack = (self.root / "docs" / "context-pack.md").read_text(encoding="utf-8")
        self.assertIn("Folders outside the project", pack)
        self.assertIn(f"`saves` `{posix(self.saves)}`: Save slots", pack)
        self.assertNotIn("protected", pack)  # the live state stays out of the committed pack

    def test_no_folders_declared(self):
        write_config(self.root, 'schema_version = 1\n\n[project]\nname = "lab"\n')
        code, _, err = self.cli("save", "x", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("declares no [folders", err)
        self.assertIsNone(cp.status_protection(self.root))
        self.assertNotIn("backup-missing", [f.code for f in diagnose(self.root).findings])
