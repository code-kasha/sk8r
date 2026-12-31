"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from sk8r.core.safewrite import SafeFileWriter
from sk8r.core.undo import UndoStore


def _to_crlf(path: Path) -> None:
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))


def _to_lf(path: Path) -> None:
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))


class UndoHistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "project"
        self.root.mkdir()
        self.file = self.root / "log.md"
        self.writer = SafeFileWriter(self.root, state_dir=Path(tmp.name) / "state")
        self.undo = UndoStore(self.root, state_dir=Path(tmp.name) / "state", writer=self.writer)
        self.writer.set_commit_callback(lambda r: self.undo.record_receipt(r, command="test"))

    def _undone(self) -> int:
        return self.undo.apply_undo(confirmed=True).undone_count

    def test_changed_line_endings_do_not_stop_undo(self) -> None:
        for newline, convert in ((b"\n", _to_crlf), (b"\r\n", _to_lf)):
            with self.subTest(written_with=newline):
                self.writer.write_bytes("log.md", b"one" + newline)
                self.writer.write_bytes("log.md", b"one" + newline + b"two" + newline)
                self.writer.append_bytes("log.md", b"three" + newline)
                self.writer.append_bytes("log.md", b"four" + newline)
                convert(self.file)
                self.assertEqual(self.undo.plan_undo().actionable_count, 4)
                self.assertEqual(self._undone(), 4)
                self.assertFalse(self.file.exists())

    def test_undo_after_a_line_ending_change_keeps_the_earlier_text(self) -> None:
        self.file.write_bytes(b"mine\nalso mine\n")
        self.writer.append_bytes("log.md", b"added\n")
        _to_crlf(self.file)
        self.assertEqual(self._undone(), 1)
        self.assertEqual(self.file.read_bytes(), b"mine\r\nalso mine\r\n")

    def test_real_edits_still_stop_undo_when_line_endings_changed(self) -> None:
        for edited in (b"one\r\ntwo!\r\n", b"one\r\ntwo\n", b"one\r\ntwo\r\n\r\n", b"one\rtwo\r", b"one\r\r\ntwo\r\r\n"):
            for append in (False, True):
                with self.subTest(edited=edited, append=append):
                    self.file.unlink(missing_ok=True)
                    if append:
                        self.file.write_bytes(b"one\n")
                        self.writer.append_bytes("log.md", b"two\n")
                    else:
                        self.writer.write_bytes("log.md", b"one\ntwo\n")
                    self.file.write_bytes(edited)
                    self.assertEqual(self._undone(), 0)
                    self.assertEqual(self.file.read_bytes(), edited)

    def test_edit_during_undo_is_noticed_when_line_endings_changed(self) -> None:
        self.file.write_bytes(b"mine\n")
        self.writer.append_bytes("log.md", b"added\n")
        _to_crlf(self.file)
        self.undo.set_before_replace_hook(lambda path: path.write_bytes(b"mine\r\nedited\r\n"))
        self.assertEqual(self._undone(), 0)
        self.assertEqual(self.file.read_bytes(), b"mine\r\nedited\r\n")

    def test_damaged_history_keeps_older_steps_after_the_next_save(self) -> None:
        for name in ("a.txt", "b.txt"):
            self.writer.write_text(name, "v1\n")
        self.undo.history_file.write_text("{broken\n", encoding="utf-8")
        self.writer.write_text("c.txt", "v1\n")
        active, damaged = self.undo.load_active_records()
        self.assertEqual([r.relative_path for r in active], ["c.txt", "b.txt", "a.txt"])
        self.assertEqual(len(damaged), 1)
        self.assertEqual(self._undone(), 3)
        self.assertEqual(self.undo.load_active_records()[0], ())

    def test_damaged_line_in_the_middle_keeps_the_order_and_undone_steps(self) -> None:
        for number in range(4):
            self.writer.write_text("a.txt", f"v{number}\n")
        self.writer.write_text("undone.txt", "v1\n")
        self.undo.apply_undo(confirmed=True)
        for number in range(4):
            self.writer.write_text("a.txt", f"w{number}\n")
        lines = self.undo.history_file.read_text(encoding="utf-8").splitlines()
        expected = [r.record_id for r in self.undo.load_active_records()[0]]
        for index in range(len(lines)):
            with self.subTest(damaged_line=index + 1):
                broken = [*lines[:index], "{broken", *lines[index + 1 :]]
                self.undo.history_file.write_text("\n".join(broken) + "\n", encoding="utf-8")
                self.assertEqual([r.record_id for r in self.undo.load_active_records()[0]], expected)

    def test_step_missing_from_the_second_copy_keeps_its_place(self) -> None:
        for name in ("a.txt", "b.txt"):
            self.writer.write_text(name, "v1\n")
        copy = self.undo.last_good_file.read_bytes()
        self.writer.write_text("a.txt", "v2\n")
        newest = self.undo.history_file.read_text(encoding="utf-8").splitlines()[-1]
        self.undo.last_good_file.write_bytes(copy)
        self.undo.history_file.write_text("{broken\n" + newest + "\n", encoding="utf-8")
        self.assertEqual([r.relative_path for r in self.undo.load_active_records()[0]], ["a.txt", "b.txt", "a.txt"])
        self.assertEqual(self._undone(), 3)

    def test_damaged_line_blocks_its_file_however_the_path_is_written(self) -> None:
        self.writer.write_text("dir/a.txt", "v1\n")
        spellings = ["./dir/a.txt", "dir//a.txt", "dir/x/../a.txt", "dir\\a.txt"]
        for spelling in [*spellings, "DIR/A.TXT"] if os.name == "nt" else spellings:
            with self.subTest(spelling=spelling):
                line = json.dumps({"type": "change", "relative_path": spelling, "kind": "bogus"})
                self.undo.history_file.write_text(line + "\n", encoding="utf-8")
                self.assertEqual(self.undo.plan_undo().actionable_count, 0)
                good = self.undo.last_good_file.read_text(encoding="utf-8")
                self.undo.history_file.write_text(line + "\n" + good, encoding="utf-8")
                self.assertEqual(self.undo.plan_undo().actionable_count, 0)

    def test_damaged_backup_blocks_undo_of_deleted_file(self) -> None:
        (self.root / "gone.txt").write_text("original\n", encoding="utf-8")
        receipt = self.writer.remove_file("gone.txt")
        assert receipt.backup_path is not None
        receipt.backup_path.write_text("corrupted\n", encoding="utf-8")
        plan = self.undo.plan_undo()
        self.assertEqual(plan.actionable_count, 0)
        self.assertFalse(plan.items[0].will_undo)
        self.assertIn("backup", (plan.items[0].reason or "").lower())
        self.assertEqual(self._undone(), 0)
        self.assertFalse((self.root / "gone.txt").exists())


if __name__ == "__main__":
    unittest.main()
