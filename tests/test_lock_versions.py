"""
Written by: Claude Opus 5.6
Reviewed by: PENDING
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from sk8r.core.errors import LockBusyError
from sk8r.core.safewrite.lock import WorkspaceLock, inspect_lock_file


def _older_version_payload() -> bytes:
    pid_ns = os.readlink("/proc/self/ns/pid") if sys.platform.startswith("linux") else None
    stamp = {
        "id": "older", "pid": os.getpid(), "host": socket.gethostname(),
        "os": sys.platform, "pid_ns": pid_ns, "time_ns": time.time_ns(),
    }
    return json.dumps(stamp).encode("utf-8")


class LockVersionTests(unittest.TestCase):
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

            path.write_bytes(b"")
            writer = threading.Timer(0.015, path.write_bytes, args=(payload,))
            writer.start()
            with self.assertRaises(LockBusyError):
                WorkspaceLock(path).acquire()
            writer.join()
            self.assertEqual(path.read_bytes(), payload)

            path.unlink()
            with WorkspaceLock(path):
                guidance = str(inspect_lock_file(path)["guidance"])
                self.assertNotIn("delete", guidance)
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
