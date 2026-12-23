"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-21
Docs: src/sk8r/docs/code/core/safewrite.md
"""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from sk8r.core.errors import (
    BackupError,
    BackupVerificationError,
    ConcurrentChangeError,
    LockBusyError,
    NonRegularFileError,
    Sk8rError,
    SymlinkRefusedError,
    UnsafePathError,
)
from sk8r.core.safewrite import SafeFileWriter, WriteReceipt, snapshot_file


class SafeFileWriterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "project"
        self.root.mkdir()
        self.state = Path(self._tmp.name) / "state"
        self.committed: list[WriteReceipt] = []
        self.writer = SafeFileWriter(self.root, state_dir=self.state, on_commit=self.committed.append)

    def tearDown(self) -> None:
        for dirpath, _, filenames in os.walk(self._tmp.name):
            for name in filenames:
                try:
                    os.chmod(Path(dirpath) / name, stat.S_IWRITE | stat.S_IREAD)
                except OSError:
                    pass
        self._tmp.cleanup()

    def test_backup_verification_and_write_failure_abort_untouched(self) -> None:
        (self.root / "important.txt").write_text("original", encoding="utf-8")

        def corrupting_verifier(backup_path: Path, expected_bytes: bytes, expected_digest: str) -> None:
            backup_path.write_bytes(b"corrupted")
            SafeFileWriter._verify_backup_file(backup_path, expected_bytes, expected_digest)

        bad_writer = SafeFileWriter(
            self.root, state_dir=self.state, on_commit=self.committed.append, backup_verifier=corrupting_verifier
        )
        with self.assertRaises(BackupVerificationError):
            bad_writer.write_text("important.txt", "new")
        self.assertEqual((self.root / "important.txt").read_text(encoding="utf-8"), "original")
        self.assertEqual(self.committed, [])

        blocker = self.state / "blocked" / "backups"
        blocker.parent.mkdir(parents=True, exist_ok=True)
        blocker.write_text("not-a-dir", encoding="utf-8")
        with self.assertRaises(BackupError):
            SafeFileWriter(self.root, state_dir=self.state / "blocked").write_text("important.txt", "new")
        self.assertEqual((self.root / "important.txt").read_text(encoding="utf-8"), "original")

    def test_concurrent_edit_create_and_replace_error_preserve_unfinished(self) -> None:
        target = self.root / "plan.md"
        target.write_text("v1\n", encoding="utf-8")
        stale = snapshot_file(target)
        target.write_text("v2-human\n", encoding="utf-8")
        with self.assertRaises(ConcurrentChangeError) as stale_ctx:
            self.writer.write_text("plan.md", "v3-ai\n", expected_snapshot=stale)
        self.assertEqual(target.read_text(encoding="utf-8"), "v2-human\n")
        preserved = stale_ctx.exception.details.get("preserved_path")
        assert isinstance(preserved, str)
        self.assertEqual(Path(preserved).read_text(encoding="utf-8"), "v3-ai\n")

        hooked = SafeFileWriter(
            self.root,
            state_dir=self.state,
            on_commit=self.committed.append,
            before_replace_hook=lambda p: p.write_text("race\n", encoding="utf-8"),
        )
        with self.assertRaises(ConcurrentChangeError):
            hooked.write_text("fresh.txt", "sk8r\n")
        self.assertEqual((self.root / "fresh.txt").read_text(encoding="utf-8"), "race\n")
        self.assertEqual(list(self.root.glob(".sk8r-stage-*")), [])

        real_replace = os.replace
        with (
            mock.patch(
                "sk8r.core.safewrite.atomic.os.replace",
                side_effect=lambda s, d: (
                    (_ for _ in ()).throw(PermissionError("busy"))
                    if Path(d).resolve(strict=False) == target.resolve(strict=False)
                    else real_replace(s, d)
                ),
            ),
            self.assertRaises(Sk8rError) as err_ctx,
        ):
            self.writer.write_text("plan.md", "failed-replace\n")
        self.assertEqual(target.read_text(encoding="utf-8"), "v2-human\n")
        preserved_err = err_ctx.exception.details.get("preserved_path")
        assert isinstance(preserved_err, str)
        self.assertEqual(Path(preserved_err).read_text(encoding="utf-8"), "failed-replace\n")

    def test_unsafe_paths_symlinks_junctions_and_local_mode_are_refused(self) -> None:
        for bad in ("", "a\x00b", "../out.txt", "/etc/passwd", "C:/x.txt", "a\\b.txt", ".git/config", "./a.txt"):
            with self.assertRaises(UnsafePathError):
                self.writer.write_text(bad, "x")

        (self.root / "dir").mkdir()
        with self.assertRaises(NonRegularFileError):
            self.writer.write_text("dir", "x")

        outside_dir = Path(self._tmp.name) / "outside"
        outside_dir.mkdir()
        if os.name == "nt":
            junc = self.root / "junc"
            proc = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(junc), str(outside_dir)], capture_output=True, text=True, check=False
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with self.assertRaises(SymlinkRefusedError):
                self.writer.write_text("junc/escape.txt", "no")
            self.assertFalse((outside_dir / "escape.txt").exists())
        else:
            link = self.root / "link"
            os.symlink(outside_dir, link)
            with self.assertRaises(SymlinkRefusedError):
                self.writer.write_text("link/escape.txt", "no")

        local_writer = SafeFileWriter(self.root, state_dir=self.state, local_mode=True)
        with self.assertRaises(UnsafePathError):
            local_writer.write_text("in-project.txt", "no")
        rec = local_writer.write_text("local.toml", "ok = true\n", local_state=True)
        self.assertTrue(rec.local_only)
        self.assertTrue((self.state / "local.toml").is_file())

    def test_lock_contention_readonly_replace_and_concurrent_appends(self) -> None:
        with self.writer.lock("write"), self.assertRaises(LockBusyError):
            self.writer.write_text("blocked.txt", "no")

        ro = self.root / "ro.txt"
        ro.write_text("old", encoding="utf-8")
        os.chmod(ro, stat.S_IREAD)
        receipt = self.writer.write_text("ro.txt", "new")
        assert receipt.backup_path is not None
        self.assertEqual(ro.read_text(encoding="utf-8"), "new")
        self.assertEqual(receipt.backup_path.read_text(encoding="utf-8"), "old")

        shared = SafeFileWriter(self.root, state_dir=self.state, lock_timeout_seconds=5.0)
        with ThreadPoolExecutor(max_workers=6) as pool:
            receipts = list(pool.map(lambda i: shared.append_bytes("shared.log", f"line-{i}\n".encode()), range(6)))

        self.assertEqual(len({r.record_id for r in receipts}), 6)
        self.assertEqual(
            set((self.root / "shared.log").read_text(encoding="utf-8").splitlines()), {f"line-{i}" for i in range(6)}
        )


if __name__ == "__main__":
    unittest.main()
