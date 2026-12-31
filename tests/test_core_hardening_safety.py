"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), GPT-6.3 Astra, Claude Opus 5.5, Claude Opus 5.6, Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from sk8r.core import Project, SafeFileWriter, UndoStore, WorkspaceLock
from sk8r.core.doctor import Doctor
from sk8r.core.errors import LockBusyError, SymlinkRefusedError, UndoError, UnsafePathError
from sk8r.core.paths import assert_safe_private_path, inspect_link_state, resolve_state_dir
from sk8r.core.safewrite.lock import inspect_lock_file
from sk8r.handoff import open_handoff_service
from tests.support import make_dir_link as _make_dir_link


def _dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(timeout=10)
    return proc.pid


class CoreHardeningSafetyTests(unittest.TestCase):
    def test_undo_preflight_and_post_commit_primary_secondary_and_marker_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            root.mkdir()
            (root / "doc.txt").write_text("old", encoding="utf-8")

            blocked_state = Path(tmp) / "state-preflight"
            blocked_state.mkdir()
            (blocked_state / "undo").write_text("not-a-dir", encoding="utf-8")
            project = Project(root, state_dir=blocked_state)
            with self.assertRaises(UndoError) as pre_ctx:
                project.writer.write_text("doc.txt", "should-not-write")
            self.assertEqual((root / "doc.txt").read_text(encoding="utf-8"), "old")
            self.assertFalse(pre_ctx.exception.details.get("committed"))
            self.assertEqual(pre_ctx.exception.details.get("stage"), "preflight")

            state_primary = Path(tmp) / "state-primary"
            proj_primary = Project(root, state_dir=state_primary)

            def break_primary(_target: Path) -> None:
                (state_primary / "undo" / "history.jsonl").mkdir(exist_ok=True)

            proj_primary.writer._before_replace_hook = break_primary
            with self.assertRaises(UndoError) as pri_ctx:
                proj_primary.writer.write_text("doc.txt", "new")
            self.assertEqual((root / "doc.txt").read_text(encoding="utf-8"), "new")
            details = pri_ctx.exception.details
            self.assertTrue(details["committed"])
            self.assertEqual(details["status"], "unrecorded")
            self.assertFalse(details["primary_recorded"])
            self.assertTrue(details["has_full_backup"])
            self.assertTrue(details["recovery_written"])
            backup_path = details["backup_path"]
            recovery_path = details["recovery_path"]
            assert isinstance(backup_path, str) and isinstance(recovery_path, str)
            self.assertEqual(Path(backup_path).read_text(encoding="utf-8"), "old")
            self.assertTrue(Path(recovery_path).is_file())

            doc_report = Doctor(root, state_dir=state_primary).run(quick=True)
            self.assertIn("undo.unresolved_recovery", {f.code for f in doc_report.broken})

            state_created = Path(tmp) / "state-created"
            proj_created = Project(root, state_dir=state_created)
            proj_created.writer._before_replace_hook = lambda _t: (
                state_created / "undo" / "history.jsonl"
            ).mkdir(exist_ok=True)
            with self.assertRaises(UndoError) as cre_ctx:
                proj_created.writer.write_text("brand_new.txt", "hello")
            self.assertFalse(cre_ctx.exception.details["has_full_backup"])
            self.assertIsNone(cre_ctx.exception.details["backup_path"])

            state_sec = Path(tmp) / "state-secondary"
            proj_sec = Project(root, state_dir=state_sec)
            proj_sec.writer._before_replace_hook = lambda _t: (
                state_sec / "undo" / "history.last_good.jsonl"
            ).mkdir(exist_ok=True)
            with self.assertRaises(UndoError) as sec_ctx:
                proj_sec.writer.write_text("doc.txt", "v3")
            self.assertTrue(sec_ctx.exception.details["committed"])
            self.assertEqual(sec_ctx.exception.details["status"], "incomplete_redundancy")
            self.assertTrue(sec_ctx.exception.details["primary_recorded"])
            self.assertFalse(sec_ctx.exception.details["redundancy_recorded"])
            self.assertFalse(sec_ctx.exception.details["recovery_written"])

            state_nomarker = Path(tmp) / "state-nomarker"
            proj_nm = Project(root, state_dir=state_nomarker)

            def break_both(_target: Path) -> None:
                (state_nomarker / "undo" / "history.jsonl").mkdir(exist_ok=True)
                (state_nomarker / "unfinished").write_text("blocked", encoding="utf-8")

            proj_nm.writer._before_replace_hook = break_both
            with self.assertRaises(UndoError) as nm_ctx:
                proj_nm.writer.write_text("doc.txt", "v4")
            self.assertTrue(nm_ctx.exception.details["committed"])
            self.assertFalse(nm_ctx.exception.details["recovery_written"])
            self.assertIsNone(nm_ctx.exception.details["recovery_path"])

    def test_duplicate_receipt_dedup_and_undo_blocks_across_unresolved_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            state = Path(tmp) / "state"
            root.mkdir()
            project = Project(root, state_dir=state)
            receipt = project.writer.write_text("note.txt", "v1")
            project.writer.write_text("note.txt", "v2")

            fresh_undo = UndoStore(root, state_dir=state, writer=project.writer)
            self.assertIsNone(fresh_undo.record_receipt(receipt))
            lines = (state / "undo" / "history.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 2)

            with (state / "undo" / "history.jsonl").open("a", encoding="utf-8") as handle:
                handle.write('{"type":"change","sequence_ns":' + ("9" * 5000) + "}\n")
            _, damaged_big = fresh_undo.load_active_records()
            self.assertTrue(any("unreadable JSON" in d.reason for d in damaged_big))

            marker_path = state / "unfinished" / "recovery-wr-unrec-1.json"
            marker_path.parent.mkdir(parents=True, exist_ok=True)
            marker_path.write_text(
                json.dumps(
                    {
                        "type": "unrecorded_mutation",
                        "record_id": "wr-unrec-1",
                        "relative_path": "note.txt",
                        "kind": "modified",
                        "committed": True,
                        "primary_recorded": False,
                    }
                ),
                encoding="utf-8",
            )
            plan = project.undo.plan_undo()
            self.assertTrue(plan.items)
            self.assertTrue(all(not item.will_undo for item in plan.items))
            res = project.undo.apply_undo(plan, confirmed=True)
            self.assertEqual(res.undone_count, 0)
            self.assertEqual((root / "note.txt").read_text(encoding="utf-8"), "v2")

    def test_private_state_symlinks_and_inaccessible_path_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            outside = Path(tmp) / "outside"
            root.mkdir()
            outside.mkdir()
            (root / "file.txt").write_text("old", encoding="utf-8")

            linked_state = Path(tmp) / "linked-state"
            _make_dir_link(linked_state, outside)
            with self.assertRaises(SymlinkRefusedError):
                resolve_state_dir(root, state_dir=linked_state)

            for sub in ("backups", "locks", "undo", "unfinished"):
                state = Path(tmp) / f"state-{sub}"
                state.mkdir()
                _make_dir_link(state / sub, outside)
                writer = SafeFileWriter(root, state_dir=state)
                undo = UndoStore(root, state_dir=state, writer=writer)
                writer.add_preflight_callback(undo.preflight_record)
                writer.add_commit_callback(undo.record_receipt)
                with self.assertRaises(SymlinkRefusedError):
                    if sub == "unfinished":
                        stale = writer.write_text("file.txt", "mid").before_snapshot
                        writer.write_text("file.txt", "conflict", expected_snapshot=stale)
                    else:
                        writer.write_text("file.txt", f"write-{sub}")
            self.assertEqual(list(outside.iterdir()), [])

            with (
                mock.patch("sk8r.core.paths.os.lstat", side_effect=PermissionError("denied")),
                self.assertRaises(UnsafePathError),
            ):
                inspect_link_state(root / "file.txt")

            with self.assertRaises(UnsafePathError):
                assert_safe_private_path(root, root / ".." / "outside")

            state_link_post = Path(tmp) / "state-link-post"
            proj_lp = Project(root, state_dir=state_link_post)

            def symlink_after_preflight(_target: Path) -> None:
                _make_dir_link(state_link_post / "undo" / "history.jsonl", outside)
                _make_dir_link(state_link_post / "unfinished", outside)

            proj_lp.writer._before_replace_hook = symlink_after_preflight
            with self.assertRaises(UndoError) as lp_ctx:
                proj_lp.writer.write_text("file.txt", "post-link")
            self.assertTrue(lp_ctx.exception.details["committed"])
            self.assertEqual(lp_ctx.exception.details["status"], "unrecorded")
            self.assertFalse(lp_ctx.exception.details["recovery_written"])

    def test_lock_diagnostics_for_live_stale_malformed_and_handoff_helper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            state = Path(tmp) / "state"
            root.mkdir()
            locks_dir = state / "locks"
            locks_dir.mkdir(parents=True)
            lock_path = locks_dir / "write.lock"

            lock = WorkspaceLock(lock_path, timeout_seconds=0.0)
            with lock:
                with self.assertRaises(LockBusyError) as live_ctx:
                    WorkspaceLock(lock_path, timeout_seconds=0.0).acquire()
                self.assertEqual(live_ctx.exception.details.get("state"), "live")
                self.assertEqual(live_ctx.exception.details.get("pid"), os.getpid())

            dead = _dead_pid()
            pid_ns = os.readlink("/proc/self/ns/pid") if sys.platform.startswith("linux") else None
            lock_path.write_text(
                json.dumps(
                    {
                        "id": "dead-1",
                        "pid": dead,
                        "host": socket.gethostname(),
                        "os": sys.platform,
                        "pid_ns": pid_ns,
                        "time_ns": time.time_ns() - 5_000_000_000,
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            self.assertEqual(inspect_lock_file(lock_path)["state"], "stale_pid")
            report = Doctor(root, state_dir=state).run(quick=True)
            lock_findings = [f for f in report.tidy if f.code == "state.lock_present"]
            self.assertEqual(len(lock_findings), 1)
            self.assertIn("stale_pid", lock_findings[0].summary)

            with WorkspaceLock(lock_path, timeout_seconds=0.0):
                self.assertEqual(inspect_lock_file(lock_path)["pid"], os.getpid())
            self.assertEqual(inspect_lock_file(lock_path)["state"], "absent")
            tidy_locks = [f for f in Doctor(root, state_dir=state).run(quick=True).tidy if f.code == "state.lock_present"]
            self.assertEqual(tidy_locks, [])
            lock_path.write_text("not-valid-lock-data", encoding="utf-8")
            self.assertEqual(inspect_lock_file(lock_path)["state"], "malformed")
            lock_path.write_text(json.dumps({"pid": 10**40, "time_ns": 10**400}), encoding="utf-8")
            self.assertEqual(inspect_lock_file(lock_path)["state"], "malformed")
            lock_path.unlink()
            held = WorkspaceLock(lock_path, timeout_seconds=0.0)
            held.acquire()
            opened, done, retries = threading.Event(), threading.Event(), 0

            def brief_reader() -> None:
                with lock_path.open("rb", buffering=0):
                    opened.set()
                    done.wait(timeout=10.0)

            def close_on_retry(_seconds: float) -> None:
                nonlocal retries
                retries += 1
                done.set()
                reader.join(timeout=10.0)

            reader = threading.Thread(target=brief_reader)
            reader.start()
            try:
                self.assertTrue(opened.wait(timeout=10.0))
                with mock.patch("sk8r.core.safewrite.lock.time.sleep", side_effect=close_on_retry):
                    held.release()
            finally:
                done.set()
                reader.join(timeout=10.0)
            if os.name == "nt":
                self.assertEqual(retries, 1)
                self.assertFalse(lock_path.exists())
            with WorkspaceLock(lock_path, timeout_seconds=0.0):
                pass
            project = Project(root, state_dir=state)
            self.assertFalse(hasattr(project, "handoffs"))
            svc = open_handoff_service(project)
            created = svc.create(from_actor="gemini-4-neon", summary="Acyclic helper check")
            self.assertEqual(svc.read(created.handoff_id).summary, "Acyclic helper check")


if __name__ == "__main__":
    unittest.main()
