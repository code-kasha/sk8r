"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-27
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.core.errors import BackupError, ConfirmationRequiredError
from sk8r.core.safewrite import SafeFileWriter
from sk8r.core.undo import UndoStore
from sk8r.core.undo.restore import keep_copy


class UndoStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "project"
        self.root.mkdir()
        self.state = Path(self._tmp.name) / "state"
        self.writer = SafeFileWriter(self.root, state_dir=self.state)
        self.undo = UndoStore(self.root, state_dir=self.state, writer=self.writer)
        self.writer.set_commit_callback(lambda r: self.undo.record_receipt(r, command="test"))

    def tearDown(self) -> None:
        for dirpath, _, filenames in os.walk(self._tmp.name):
            for name in filenames:
                try:
                    os.chmod(Path(dirpath) / name, stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    pass
        self._tmp.cleanup()

    def test_confirmation_required_and_chained_create_modify_append_undo_cleanly(self) -> None:
        self.writer.ensure_dir("gen")
        self.writer.write_text("gen/chain.txt", "v1\n")
        self.writer.write_text("gen/chain.txt", "v2\n")
        self.writer.append_bytes("gen/chain.txt", b"v3\n")
        os.chmod(self.root / "gen" / "chain.txt", stat.S_IREAD)

        plan = self.undo.plan_undo()
        self.assertEqual(plan.actionable_count, 4)
        with self.assertRaises(ConfirmationRequiredError):
            self.undo.apply_undo(plan)

        declined = self.undo.apply_undo(plan, confirm_fn=lambda _: False)
        self.assertTrue(declined.cancelled)

        applied = self.undo.apply_undo(plan, confirm_fn=lambda _: True)
        self.assertEqual(applied.undone_count, 4)
        self.assertFalse((self.root / "gen").exists())

    def test_latest_only_takes_back_one_change_and_keeps_what_it_removes(self) -> None:
        self.writer.write_text("plan.md", "v1\n")
        self.writer.write_text("plan.md", "v2\n")
        self.writer.append_bytes("plan.md", b"why\n")
        self.writer.write_text("note.md", "only copy\n")
        self.writer.write_text("mine.md", "sk8r\n")
        (self.root / "mine.md").write_text("human\n", encoding="utf-8")

        plan = self.undo.plan_undo(latest_only=True)
        self.assertEqual([item.will_undo for item in plan.items], [False, True])
        self.assertEqual(plan.older_count, 3)
        for path, left, removed in (
            ("note.md", None, b"only copy\n"), ("plan.md", b"v2\n", b"why\n"), ("plan.md", b"v1\n", b"v2\n"),
        ):
            result = self.undo.apply_undo(self.undo.plan_undo(latest_only=True), confirmed=True)
            self.assertEqual(result.undone_count, 1)
            done = result.outcomes[-1]
            assert done.kept_path is not None
            self.assertEqual((done.record.relative_path, done.kept_path.read_bytes()), (path, removed))
            target = self.root / path
            self.assertEqual(target.read_bytes() if target.exists() else None, left)
        self.assertEqual((self.root / "mine.md").read_text(encoding="utf-8"), "human\n")

    def test_nothing_is_undone_when_the_copy_cannot_be_kept(self) -> None:
        self.writer.write_text("a.md", "v1\n")
        self.writer.write_text("b.md", "v1\n")
        self.writer.write_text("b.md", "v2\n")
        self.writer.write_text("c.md", "v1\n")
        self.writer.append_bytes("c.md", b"more\n")
        with mock.patch("sk8r.core.undo.restore.write_verified_backup", side_effect=BackupError("disk full")):
            result = self.undo.apply_undo(confirmed=True)
        self.assertEqual(result.undone_count, 0)
        self.assertIn("couldn't keep a copy", result.outcomes[0].reason or "")
        self.assertEqual([(self.root / name).read_bytes() for name in ("a.md", "b.md", "c.md")], [b"v1\n", b"v2\n", b"v1\nmore\n"])
        self.assertEqual(list(self.root.glob(".sk8r-undo-*")), [])

    def test_a_file_swapped_during_the_copy_is_never_undone(self) -> None:
        for name, steps in (("new.md", 0), ("edited.md", 1), ("grown.md", 2)):
            with self.subTest(file=name):
                self.writer.write_text(name, "v1\n")
                if steps == 1:
                    self.writer.write_text(name, "v2\n")
                elif steps == 2:
                    self.writer.append_bytes(name, b"v2\n")
                before, aside = (self.root / name).read_bytes(), self.root / "aside"

                def swap(path: Path, aside: Path = aside) -> None:
                    path.rename(aside)
                    path.write_bytes(b"x")

                def swap_back(*args: Any, name: str = name, aside: Path = aside) -> Path:
                    aside.replace(self.root / name)
                    return keep_copy(*args)

                self.undo.set_before_replace_hook(swap)
                with mock.patch("sk8r.core.undo.restore.keep_copy", side_effect=swap_back):
                    result = self.undo.apply_undo(self.undo.plan_undo(latest_only=True), confirmed=True)
                self.undo.set_before_replace_hook(None)
                kept = [path.read_bytes() for path in self.undo.backups_dir.glob("*.undone")]
                self.assertEqual((result.undone_count, kept), (0, []))
                if aside.exists():
                    aside.replace(self.root / name)
                self.assertEqual((self.root / name).read_bytes(), before)

    def test_a_kept_copy_is_never_overwritten(self) -> None:
        first = self.writer.write_text("a.md", "one\n")
        self.writer.write_text("b.md", "two\n")
        rows = [json.loads(line) for line in self.undo.history_file.read_text(encoding="utf-8").splitlines()]
        rows[1]["record_id"] = first.record_id
        self.undo.history_file.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        result = self.undo.apply_undo(confirmed=True)
        kept = sorted(item.kept_path.read_bytes() for item in result.outcomes if item.kept_path is not None)
        self.assertEqual(kept, [b"one\n", b"two\n"])

    def test_user_edited_file_blocks_overlapping_older_changes_and_keeps_backup(self) -> None:
        (self.root / "doc.txt").write_text("v0\n", encoding="utf-8")
        self.writer.write_text("doc.txt", "v1\n")
        self.writer.write_text("doc.txt", "v2\n")
        (self.root / "doc.txt").write_text("v3-human\n", encoding="utf-8")

        plan = self.undo.plan_undo()
        self.assertFalse(plan.items[0].will_undo)
        self.assertFalse(plan.items[1].will_undo)
        self.assertIn("newer change", plan.items[1].reason or "")
        assert plan.items[0].backup_path is not None
        self.assertEqual(plan.items[0].backup_path.read_text(encoding="utf-8"), "v1\n")

        res = self.undo.apply_undo(plan, confirmed=True)
        self.assertEqual(res.undone_count, 0)
        self.assertEqual((self.root / "doc.txt").read_text(encoding="utf-8"), "v3-human\n")

    def test_planned_entries_skipped_and_damaged_history_protects_affected_path(self) -> None:
        (self.root / "untouched.txt").write_text("keep\n", encoding="utf-8")
        self.undo.record_planned(record_id="plan-1", relative_path="untouched.txt", kind="created")
        self.writer.write_text("edited.txt", "v1\n")
        self.writer.write_text("ok.txt", "clean\n")

        lines = self.undo.history_file.read_text(encoding="utf-8").splitlines()
        mutated: list[str] = ["{corrupt truncated"]
        for raw in lines:
            obj = json.loads(raw)
            if obj.get("relative_path") == "edited.txt":
                obj.pop("after_sha256", None)
            mutated.append(json.dumps(obj, separators=(",", ":"), sort_keys=True))
        self.undo.history_file.write_text("\n".join(mutated) + "\n", encoding="utf-8")
        (self.root / "edited.txt").write_text("hand-edited\n", encoding="utf-8")

        plan = self.undo.plan_undo()
        self.assertEqual(len(plan.damaged), 2)
        self.assertEqual([item.record.relative_path for item in plan.items], ["ok.txt"])

        res = self.undo.apply_undo(plan, confirmed=True)
        self.assertEqual(res.undone_count, 1)
        self.assertEqual((self.root / "untouched.txt").read_text(encoding="utf-8"), "keep\n")
        self.assertEqual((self.root / "edited.txt").read_text(encoding="utf-8"), "hand-edited\n")
        self.assertFalse((self.root / "ok.txt").exists())

    def test_corrupted_backup_and_concurrent_edit_during_restore_are_safe(self) -> None:
        (self.root / "cfg.toml").write_text("good\n", encoding="utf-8")
        rec1 = self.writer.write_text("cfg.toml", "updated\n")
        assert rec1.backup_path is not None
        rec1.backup_path.write_text("tampered\n", encoding="utf-8")
        self.assertFalse(self.undo.plan_undo().items[0].will_undo)

        (self.root / "schedule.txt").write_text("Saturday\n", encoding="utf-8")
        rec2 = self.writer.write_text("schedule.txt", "Sunday\n")
        assert rec2.backup_path is not None

        self.undo.set_before_replace_hook(lambda t: t.write_text("Monday\n", encoding="utf-8"))
        plan = self.undo.plan_undo()
        res = self.undo.apply_undo(plan, confirmed=True)
        self.assertEqual(res.undone_count, 0)
        self.assertEqual((self.root / "schedule.txt").read_text(encoding="utf-8"), "Monday\n")
        self.assertEqual(rec2.backup_path.read_text(encoding="utf-8"), "Saturday\n")
        self.assertEqual(list(self.root.glob(".sk8r-undo-*")), [])


if __name__ == "__main__":
    unittest.main()
