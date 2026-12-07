"""Switching declared folders to a checkpoint (Phase 8, Step 8.4)."""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from support import symlink_or_skip
from test_checkpoint import CheckpointTestCase

from sk8r import checkpoint as cp
from sk8r import switch as sw


def tree(*folders: Path) -> dict[str, tuple[bytes, int]]:
    """Every file's content and modification time."""
    return {
        str(p): (p.read_bytes(), p.stat().st_mtime_ns) for folder in folders for p in folder.rglob("*") if p.is_file()
    }


class SwitchTestCase(CheckpointTestCase):
    """Build A is saved, then the folders become build B (changed, added and removed files), also saved."""

    def setUp(self):
        super().setUp()
        self.mods = self.game / "archive" / "pc" / "mod"
        self.save("build-a")
        self.a = self.live()
        (self.settings / "UserSettings.json").write_text('{"fov": 100, "hdr": true}', encoding="utf-8")
        (self.mods / "a.archive").unlink()
        (self.mods / "extra").mkdir()
        (self.mods / "extra" / "b.archive").write_bytes(b"mod-b")
        self.save("build-b")
        self.b = self.live()

    def cli(self, *args):
        # A checkpoint's folder name is precise to the second; tests are faster than that.
        self.calls = getattr(self, "calls", 0) + 1
        with mock.patch.object(cp, "_STAMP", f"20260101T{self.calls:06}Z"):
            return super().cli(*args)

    def live(self):
        return tree(self.saves, self.settings, self.game)

    def switch(self, label="build-a", *args):
        return self.cli("switch", label, "--yes", *args)

    def result(self, label="build-a", *args) -> dict:
        _, out, _ = self.switch(label, "--json", *args)
        return json.loads(out)

    def safeties(self):
        return [c for c in cp.list_checkpoints(self.store)[0] if c.data["kind"] == "safety"]


class SwitchTests(SwitchTestCase):
    def test_there_and_back(self):
        code, out, err = self.switch()
        self.assertEqual(code, 0, err)
        self.assertIn("To go back: sk8r checkpoint switch", out)
        self.assertEqual(self.live(), self.a)
        self.assertFalse((self.mods / "extra").exists())  # emptied by the removal
        (safety,) = self.safeties()
        self.assertEqual(safety.label, "before-build-a")
        self.assertEqual(cp.verify(safety), [])
        self.assertEqual(self.cli("guard")[0], 0)  # the live files match build-a, though the safety one is newer
        code, _, err = self.switch(safety.path.name)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.live(), self.b)
        self.assertEqual(self.cli("guard")[0], 0)

    def test_dry_run_and_unconfirmed_write_nothing(self):
        stored = tree(self.store)
        code, out, _ = self.cli("switch", "build-a", "--dry-run")
        self.assertEqual(code, 0)
        for text in ("add 1", "overwrite 1", "remove 1", "Back up the current state first"):
            self.assertIn(text, out)
        code, out, _ = self.cli("switch", "build-a", "--dry-run", "--json")
        plan = json.loads(out)
        self.assertEqual(plan["state"], "planned")
        mods = next(f for f in plan["folders"] if f["folder"] == "game-mods")
        self.assertEqual(mods["added"], ["archive/pc/mod/a.archive"])
        self.assertEqual(mods["removed"], ["archive/pc/mod/extra/b.archive"])
        self.assertEqual(self.cli("switch", "build-a")[0], 1)
        self.assertEqual((self.live(), tree(self.store)), (self.b, stored))

    def test_already_there(self):
        self.assertEqual(self.result("build-b")["state"], "unchanged")
        self.assertEqual(self.safeties(), [])

    def test_one_folder(self):
        self.assertEqual(self.result("build-a", "--folder", "settings")["state"], "switched")
        self.assertIn("80", (self.settings / "UserSettings.json").read_text(encoding="utf-8"))
        self.assertTrue((self.mods / "extra" / "b.archive").exists())
        self.assertEqual(list(self.safeties()[0].data["folders"]), ["settings"])

    def test_unsaved_changes_are_backed_up(self):
        (self.saves / "ManualSave-5" / "sav.dat").write_bytes(b"an hour of play")
        before = self.live()
        self.assertEqual(self.result()["state"], "switched")
        self.assertEqual(self.live(), self.a)
        self.assertEqual(self.result(self.safeties()[0].path.name)["state"], "switched")
        self.assertEqual(self.live(), before)

    def test_emptied_folder_can_be_filled_again(self):
        (self.saves / "ManualSave-5" / "sav.dat").unlink()
        self.assertEqual(self.result("build-b")["state"], "switched")
        self.assertEqual(self.live(), self.b)

    def test_uncovered_files_are_left_alone(self):
        self.assertEqual(self.result()["state"], "switched")
        self.assertEqual((self.mods / "skip.log").read_bytes(), b"log")
        self.assertEqual((self.game / "bin" / "game.exe").stat().st_size, 5000)

    def test_hard_links_are_refused_unless_allowed(self):
        staging = self.tmp / "staging.json"
        live = self.settings / "UserSettings.json"
        os.link(live, staging)
        before, stored = staging.read_bytes(), tree(self.store)
        code, out, _ = self.cli("switch", "build-a", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("1 of these are hard-linked", out)
        self.assertIn("Would stop: 1 file(s)", out)
        self.assertIn("Some programs keep one file under two names.", out)
        code, _, err = self.switch()
        self.assertEqual(code, 1)
        self.assertIn("Some programs keep one file under two names.", err)
        self.assertIn("--allow-hard-links", err)
        self.assertEqual((self.live(), tree(self.store)), (self.b, stored))  # not even a safety checkpoint
        self.assertTrue(os.path.samefile(live, staging))
        self.assertEqual(self.result("build-a", "--folder", "saves")["state"], "unchanged")
        self.assertEqual(self.result("build-a", "--folder", "game-mods")["state"], "switched")
        self.assertTrue(os.path.samefile(live, staging))
        self.assertEqual(self.result("build-a", "--allow-hard-links")["state"], "switched")
        self.assertEqual(staging.read_bytes(), before)
        self.assertEqual(self.live(), self.a)

    def test_hard_linked_file_to_remove_is_refused(self):
        os.link(self.mods / "extra" / "b.archive", self.tmp / "staged.archive")
        result = self.result()
        self.assertEqual((result["state"], result["safety"]), ("stopped", None))
        mods = next(f for f in result["folders"] if f["folder"] == "game-mods")
        self.assertEqual(mods["hard_linked"], ["archive/pc/mod/extra/b.archive"])
        self.assertEqual(self.live(), self.b)

    def test_unchanged_hard_links_do_not_matter(self):
        os.link(self.saves / "ManualSave-5" / "sav.dat", self.tmp / "other.dat")
        self.assertEqual(self.result()["state"], "switched")
        self.assertTrue(os.path.samefile(self.saves / "ManualSave-5" / "sav.dat", self.tmp / "other.dat"))

    def test_letter_case_is_one_file_where_the_file_system_says_so(self):
        (self.mods / "Mod.archive").write_bytes(b"one")
        self.save("upper")
        (self.mods / "Mod.archive").unlink()
        (self.mods / "mod.archive").write_bytes(b"two!")
        before = self.live()
        self.assertEqual(self.result("upper")["state"], "switched")
        names = [p.name for p in self.mods.iterdir() if p.name.casefold() == "mod.archive"]
        self.assertEqual(names, ["Mod.archive"])
        self.assertEqual((self.mods / "Mod.archive").read_bytes(), b"one")
        with mock.patch.object(sw, "_mismatches", side_effect=[["broken"], []]):
            self.assertEqual(self.result(self.safeties()[0].path.name)["state"], "restored")
        self.assertEqual((self.mods / "Mod.archive").read_bytes(), b"one")
        self.assertEqual(self.result(self.safeties()[-1].path.name)["state"], "switched")
        self.assertEqual(self.live(), before)

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_permissions_survive(self):
        script = self.settings / "UserSettings.json"
        script.chmod(0o750)
        self.assertEqual(self.result()["state"], "switched")
        self.assertEqual(script.stat().st_mode & 0o777, 0o750)


class RefusalTests(SwitchTestCase):
    def refused(self, text: str, label="build-a", *args):
        before, stored = self.live(), tree(self.store)
        code, _, err = self.switch(label, *args)
        self.assertNotEqual(code, 0)
        self.assertIn(text, err)
        self.assertEqual((self.live(), tree(self.store)), (before, stored))

    def stored(self, label: str) -> Path:
        return cp.find(self.store, label).path

    def test_unknown(self):
        self.refused("no checkpoint", "nope")
        self.refused("no folder", "build-a", "--folder", "nope")

    def test_not_protected(self):
        for label in ("build-a", "build-b"):
            (self.stored(label) / "folders" / "saves" / "ManualSave-5" / "sav.dat").write_bytes(b"damage!")
        self.refused("not protected", "build-a", "--folder", "settings")

    def test_damaged_target(self):
        (self.stored("build-a") / "folders" / "settings" / "UserSettings.json").write_bytes(b'{"fov": 99}')
        self.refused("does not verify")

    def test_tampered_list(self):
        path = self.stored("build-a") / "checkpoint.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["entries"][0]["path"] = "../../escape.txt"
        path.write_text(json.dumps(data), encoding="utf-8")
        self.refused("unsafe path")

    def test_other_project(self):
        path = self.stored("build-a") / "checkpoint.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**data, "project": "other"}), encoding="utf-8")
        self.refused("belongs to project")

    def test_patterns_narrowed_since(self):
        config = self.root / "sk8r.toml"
        text = config.read_text(encoding="utf-8")
        config.write_text(text.replace('"**/*.log"', '"**/*.log", "**/a.archive"'), encoding="utf-8")
        self.refused("no longer cover")

    def test_patterns_widened_since_removes_nothing_unseen(self):
        config = self.root / "sk8r.toml"
        text = config.read_text(encoding="utf-8")
        config.write_text(text.replace('["archive/pc/mod/**"]', '["archive/pc/mod/**", "bin/**"]'), encoding="utf-8")
        result = self.result()
        self.assertEqual(result["state"], "switched")
        self.assertTrue((self.game / "bin" / "game.exe").exists())
        self.assertEqual(next(f for f in result["folders"] if f["folder"] == "game-mods")["ignored"], 1)

    def test_something_in_the_way(self):
        (self.mods / "a.archive").mkdir()
        self.refused("already there")

    def test_linked_parent_is_not_followed(self):
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        (self.mods / "extra" / "b.archive").unlink()
        (self.mods / "extra").rmdir()
        symlink_or_skip(self, self.mods / "extra", elsewhere)
        self.refused("is a link", "build-b")
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_no_room(self):
        usage = mock.Mock(free=1)
        with mock.patch.object(sw.shutil, "disk_usage", return_value=usage):
            self.refused("available")


class FailureTests(SwitchTestCase):
    def test_unreliable_safety_stops(self):
        real = cp._open_source

        def locked(path):
            if path == self.saves / "ManualSave-5" / "sav.dat":
                raise PermissionError(13, "in use")
            return real(path)

        with mock.patch.object(cp, "_open_source", locked):
            result = self.result()
        self.assertEqual(result["state"], "stopped")
        self.assertIn("sav.dat", result["problems"][0])
        self.assertEqual(self.live(), self.b)

    def test_changed_since_the_plan_stops(self):
        real = sw.save

        def play(plan, project):
            (self.saves / "ManualSave-5" / "new.dat").write_bytes(b"played meanwhile")
            return real(plan, project)

        with mock.patch.object(sw, "save", play):
            result = self.result()
        self.assertEqual(result["state"], "stopped")
        self.assertIn("changed since the plan", result["problems"][0])

    def test_linked_since_the_plan_stops(self):
        real = sw.save

        def deploy(plan, project):
            os.link(self.settings / "UserSettings.json", self.tmp / "staging.json")
            return real(plan, project)

        with mock.patch.object(sw, "save", deploy):
            result = self.result()
        self.assertEqual(result["state"], "stopped")
        self.assertIn("hard-linked since the plan", result["problems"][0])
        self.assertEqual(self.live(), self.b)

    @unittest.skipUnless(sys.platform == "win32", "Windows file locks")
    def test_open_file_stops_before_any_change(self):
        with (self.settings / "UserSettings.json").open("rb"):  # readable by others, so it can be backed up
            result = self.result()
        self.assertEqual(result["state"], "stopped")
        self.assertIn("UserSettings.json", result["problems"][0])
        self.assertEqual(self.live(), self.b)

    def test_failure_at_every_step_puts_everything_back(self):
        # One add, one overwrite and one remove; break before and after each of them.
        for function in ("_place", "_remove"):
            real = getattr(sw, function)
            for nth in range(2 if function == "_place" else 1):
                for after in (False, True):
                    for error in (OSError("disk"), KeyboardInterrupt()):
                        with self.subTest(function=function, nth=nth, after=after, error=error):
                            calls = iter(range(100))

                            def broken(*args, real=real, nth=nth, after=after, error=error, calls=calls):
                                hit = next(calls) == nth
                                if hit and not after:
                                    raise error
                                real(*args)
                                if hit:
                                    raise error

                            with mock.patch.object(sw, function, broken):
                                result = self.result()
                            self.assertEqual((result["state"], result["restore_problems"]), ("restored", []))
                            self.assertEqual(self.live(), self.b)
                            self.assertEqual(list(self.game.rglob(".sk8r-*")), [])

    def test_wrong_result_is_put_back(self):
        real = sw._replace

        def spoiled(plan, safety, touched):
            real(plan, safety, touched)
            (self.settings / "UserSettings.json").write_bytes(b"spoiled")

        with mock.patch.object(sw, "_replace", spoiled):
            code, _, err = self.switch()
        self.assertEqual(code, 1)
        self.assertIn("was put back and checked", err)
        self.assertEqual(self.live(), self.b)

    def test_failed_restore_is_reported_and_can_be_repeated(self):
        def broken(*args):
            raise OSError("gone")

        real = sw._replace

        def partly(plan, safety, touched):
            real(plan, safety, touched)
            raise OSError("late")

        with mock.patch.object(sw, "_replace", partly), mock.patch.object(sw, "_undo", broken):
            code, _, err = self.switch()
        self.assertEqual(code, 1)
        self.assertIn("could not be fully put back", err)
        safety = self.safeties()[0].path.name
        self.assertIn(f"sk8r checkpoint switch {safety}", err)
        self.assertEqual(self.result(safety)["state"], "switched")
        self.assertEqual(self.live(), self.b)


if __name__ == "__main__":
    unittest.main()
