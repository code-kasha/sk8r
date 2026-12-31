"""
Written by: Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: GPT-6.3 Astra
Date: 2026-12-31
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import errno
import json
import os
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from sk8r.core.doctor import Doctor
from sk8r.core.errors import LockBusyError, Sk8rError
from sk8r.core.safewrite.lock import WorkspaceLock, inspect_lock_file


def _older_version_payload() -> bytes:
    pid_ns = os.readlink("/proc/self/ns/pid") if sys.platform.startswith("linux") else None
    stamp = {
        "id": "older", "pid": os.getpid(), "host": socket.gethostname(),
        "os": sys.platform, "pid_ns": pid_ns, "time_ns": time.time_ns(),
    }
    return json.dumps(stamp).encode("utf-8")


class LockVersionTests(unittest.TestCase):
    def test_denied_lock_write_is_distinct_from_contention(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "locks" / "write.lock"
            lock = WorkspaceLock(path)
            with mock.patch.object(lock, "_open", side_effect=PermissionError()):
                with self.assertRaisesRegex(Sk8rError, "sandbox") as denied:
                    lock.acquire()
                self.assertNotIsInstance(denied.exception, LockBusyError)
            self.assertEqual(list(path.parent.iterdir()), [])
            if os.name == "nt":
                with tempfile.NamedTemporaryFile(dir=path.parent) as held:
                    with self.assertRaises(LockBusyError):
                        WorkspaceLock(Path(held.name)).acquire()
                    self.assertEqual(held.read(), b"")
                lock.timeout_seconds = 10
                attempts = [PermissionError(), mock.DEFAULT]
                with mock.patch.object(lock, "_open", side_effect=attempts, wraps=lock._open), lock:
                    self.assertTrue(path.exists())

    def test_lock_waits_for_older_version_and_leaves_no_lockfile_behind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state" / "locks" / "write.lock"
            path.parent.mkdir(parents=True)
            payload = _older_version_payload()
            path.write_bytes(payload)
            with self.assertRaises(LockBusyError) as busy:
                WorkspaceLock(path).acquire()
            self.assertEqual(busy.exception.details.get("state"), "live")
            self.assertEqual(path.read_bytes(), payload)

            for content, state in ((b"", "unstamped"), (payload[:12], "malformed")):
                path.write_bytes(content)
                with self.assertRaises(LockBusyError) as starting:
                    WorkspaceLock(path, timeout_seconds=0.05).acquire()
                self.assertEqual(starting.exception.details.get("state"), state)
                self.assertEqual(path.read_bytes(), content)

            path.unlink()
            notes = Path(tmp) / "notes.txt"
            notes.write_bytes(b"important")
            os.link(notes, path)
            with self.assertRaises(LockBusyError):
                WorkspaceLock(path).acquire()
            self.assertEqual(notes.read_bytes(), b"important")

            path.unlink()
            with WorkspaceLock(path):
                guidance = str(inspect_lock_file(path)["guidance"])
                self.assertNotIn("delete", guidance)
            self.assertEqual(list(path.parent.iterdir()), [])

    def test_lockfile_is_never_empty_and_failed_acquire_or_open_reader_is_not_hidden(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            path = state / "locks" / "write.lock"
            with mock.patch("sk8r.core.safewrite.lock.try_lock_fd", return_value=False), self.assertRaises(LockBusyError):
                WorkspaceLock(path).acquire()
            self.assertNotEqual(path.read_bytes().strip(), b"")

            with mock.patch("sk8r.core.safewrite.lock.os.fsync", side_effect=OSError("disk")), self.assertRaises(Sk8rError):
                WorkspaceLock(path).acquire()
            self.assertEqual(list(path.parent.iterdir()), [])

            refuse_link = mock.patch.object(os, "link", side_effect=OSError(errno.ENOTSUP, "no hard links"))
            for written in ((0,), (1024, 0)):
                if os.name == "nt" and len(written) > 1:
                    continue
                with refuse_link, mock.patch("sk8r.core.safewrite.os_lock.os.write", side_effect=written), self.assertRaises(Sk8rError):
                    WorkspaceLock(path).acquire()
                self.assertEqual(list(path.parent.iterdir()), [])

            if os.name == "nt":
                held = WorkspaceLock(path)
                held.acquire()
                with path.open("rb", buffering=0):
                    held.release()
                codes = [f.code for f in Doctor(Path(tmp), state_dir=state).run(quick=True).tidy]
                self.assertIn("state.lock_present", codes)
                with WorkspaceLock(path):
                    pass
                self.assertFalse(path.exists())

    @unittest.skipIf(os.name == "nt", "Windows refuses to delete an open lockfile")
    def test_release_keeps_a_lockfile_that_replaced_the_original(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state" / "locks" / "write.lock"
            first = WorkspaceLock(path)
            first.acquire()
            path.unlink()
            with WorkspaceLock(path):
                first.release()
                with self.assertRaises(LockBusyError):
                    WorkspaceLock(path).acquire()


if __name__ == "__main__":
    unittest.main()
