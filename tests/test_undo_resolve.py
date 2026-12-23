"""
Written by: Claude Opus 5.6
Reviewed by: PENDING
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE
from sk8r.cli import main as cli_main
from sk8r.core.connection.models import MomentDecision
from sk8r.core.errors import UndoError
from sk8r.core.project import Project


def _marker(state: Path, record_id: str) -> Path:
    path = state / "unfinished" / f"recovery-{record_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"record_id": record_id, "relative_path": f"{record_id}.txt", "kind": "modified"}),
        encoding="utf-8",
    )
    return path


class UndoResolveTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.state = Path(folder.name) / "proj", Path(folder.name) / "state"
        self.root.mkdir()

    def _resolve(self, *flags: str) -> tuple[int, dict[str, Any]]:
        out, err = io.StringIO(), io.StringIO()
        base = ["--project", str(self.root), "--state-dir", str(self.state), "--json"]
        with redirect_stdout(out), redirect_stderr(err):
            code = cli_main([*base, "undo", "resolve", *flags])
        return code, json.loads(out.getvalue() or err.getvalue())

    def test_resolve_all_clears_only_the_previewed_markers(self) -> None:
        seen = _marker(self.state, "seen")
        code, preview = self._resolve("--dry-run")
        self.assertEqual(code, EXIT_OK)
        digest = str(preview["markers_digest"])

        self.assertEqual(self._resolve("--all", "--yes")[0], EXIT_USAGE)
        later = _marker(self.state, "later")
        self.assertEqual(self._resolve("--all", "--yes", "--expect-digest", digest)[0], EXIT_ERROR)
        self.assertTrue(seen.exists() and later.exists())

        digest = str(self._resolve("--dry-run")[1]["markers_digest"])
        code, done = self._resolve("--all", "--yes", "--expect-digest", digest)
        self.assertEqual((code, done["cleared_ids"]), (EXIT_OK, ["later", "seen"]))

    def test_resolve_all_is_incomplete_while_a_corrupt_marker_remains(self) -> None:
        _marker(self.state, "one")
        _marker(self.state, "two")
        corrupt = _marker(self.state, "bad")
        corrupt.write_text("{", encoding="utf-8")

        self.assertEqual(self._resolve("--id", "one", "--yes")[0], EXIT_OK)
        digest = str(self._resolve("--dry-run")[1]["markers_digest"])
        code, done = self._resolve("--all", "--yes", "--expect-digest", digest)
        self.assertEqual((code, done["ok"], done["cleared_ids"]), (EXIT_ERROR, False, ["two"]))
        self.assertEqual(self._resolve("--all", "--yes")[0], EXIT_ERROR)
        self.assertTrue(corrupt.exists())

    def test_extension_can_block_resolve(self) -> None:
        marker = _marker(self.state, "gated")
        denied = MomentDecision(allowed=False, reason="not yet", owner="demo")
        gate = "sk8r.core.connection.registry.CoreConnection.dispatch_before_action"
        with mock.patch(gate, return_value=denied) as asked:
            code, _ = self._resolve("--id", "gated", "--yes")
        self.assertEqual(code, EXIT_ERROR)
        self.assertTrue(marker.exists())
        self.assertEqual(asked.call_args.args[0]["action"], "undo.resolve")
        self.assertEqual(asked.call_args.args[0]["record_ids"], ["gated"])

    def test_index_notices_edited_history_and_never_hides_markers_on_read_errors(self) -> None:
        project = Project(self.root, state_dir=self.state)
        first = project.writer.write_text("a.txt", "one")
        project.writer.write_text("b.txt", "two")
        history = project.undo.history_file
        index = project.undo._id_index
        self.assertIn(first.record_id, index.sync(history))

        data = history.read_bytes()
        history.write_bytes(b"#" + data[1:])
        self.assertNotIn(first.record_id, index.sync(history))
        project.writer.write_text("c.txt", "three")
        self.assertNotIn(first.record_id, index.sync(history))

        marker = _marker(self.state, first.record_id)
        history.unlink()
        history.mkdir()
        with self.assertRaises(UndoError):
            index.sync(history)
        shown, _ = project.undo.list_recovery_markers()
        self.assertEqual([m.record_id for m in shown], [first.record_id])
        self.assertEqual(self._resolve("--id", first.record_id, "--yes")[0], EXIT_ERROR)
        self.assertTrue(marker.exists())


if __name__ == "__main__":
    unittest.main()
