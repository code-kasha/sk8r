"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Carbon (High), Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-27
Docs: src/sk8r/docs/code/handoff.md
"""

from __future__ import annotations

import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, main
from sk8r.core.errors import (
    ConcurrentChangeError,
    HandoffError,
    HandoffNotFoundError,
    SymlinkRefusedError,
)
from sk8r.handoff import (
    Handoff,
    HandoffService,
    HandoffStorage,
    HandoffSummary,
    MarkdownHandoffStorage,
    get_storage_backend,
    handoff_to_summary,
    list_storage_backends,
    register_storage_backend,
    validate_handoff_id,
)


class _MemoryStorage:
    def __init__(self) -> None:
        self._items: dict[str, Handoff] = {}

    def write(self, handoff: Handoff) -> Handoff:
        self._items[handoff.handoff_id] = handoff
        return handoff

    def read(self, handoff_id: str) -> Handoff:
        if handoff_id not in self._items:
            raise HandoffNotFoundError(handoff_id)
        return self._items[handoff_id]

    def latest(self, *, to_actor: str | None = None, status: str | None = None) -> Handoff | None:
        summaries = self.list_summaries(status=status, to_actor=to_actor, limit=1)
        return self._items[summaries[0].handoff_id] if summaries else None

    def list_summaries(
        self,
        *,
        status: str | None = None,
        to_actor: str | None = None,
        limit: int = 20,
    ) -> tuple[HandoffSummary, ...]:
        ordered = sorted(self._items.values(), key=lambda h: h.handoff_id, reverse=True)
        out: list[HandoffSummary] = []
        for item in ordered:
            if status is not None and item.status != status:
                continue
            if to_actor is not None and item.to_actor != to_actor:
                continue
            out.append(handoff_to_summary(item))
            if len(out) >= limit:
                break
        return tuple(out)

    def count_open(self) -> int:
        return sum(1 for item in self._items.values() if item.status == "open")

    def update_status(self, handoff_id: str, status: str) -> Handoff:
        existing = self.read(handoff_id)
        updated = Handoff(
            handoff_id=existing.handoff_id,
            created_at=existing.created_at,
            from_actor=existing.from_actor,
            to_actor=existing.to_actor,
            status=status,
            summary=existing.summary,
            next_steps=existing.next_steps,
            refs=existing.refs,
            branch=existing.branch,
            head_commit=existing.head_commit,
            notes=existing.notes,
        )
        self._items[handoff_id] = updated
        return updated


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class HandoffTests(unittest.TestCase):
    def test_invalid_date_and_self_reported_tracking_are_ignored(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = HandoffService(MarkdownHandoffStorage(root, state_dir=root / "state"))
            local = service.create(from_actor="a", summary="local")
            folder = root / ".sk8r/handoffs"
            path = folder / f"{local.handoff_id}.md"
            text = path.read_text(encoding="utf-8").replace("from: a", "from: a\ngit_tracked: true")
            path.write_text(text, encoding="utf-8")
            invalid = "20240231T100000Z-abcdef12"
            (folder / f"{invalid}.md").write_text(text.replace(local.handoff_id, invalid), encoding="utf-8")
            self.assertEqual(service.count_open(), 1)
            self.assertFalse(service.read(local.handoff_id).git_tracked)
            with self.assertRaises(HandoffNotFoundError):
                service.read(invalid)

    def test_handoff_lifecycle_header_only_reads_and_storage_seam(self) -> None:
        self.assertIn("markdown", list_storage_backends())
        self.assertIs(get_storage_backend("markdown"), MarkdownHandoffStorage)
        mem = _MemoryStorage()
        self.assertIsInstance(mem, HandoffStorage)
        register_storage_backend("memory-test", lambda *_a, **_k: mem)
        self.assertIn("memory-test", list_storage_backends())

        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            state = Path(tmp) / "state"
            root.mkdir()
            storage = MarkdownHandoffStorage(root, state_dir=state)
            service = HandoffService(storage)

            t1 = datetime(2026, 12, 23, 10, 0, 0, tzinfo=UTC)
            t2 = t1 + timedelta(minutes=5)
            first = service.create(
                from_actor="gemini-4-neon",
                to_actor="claude-opus-5-5",
                summary="Drafted storage seam",
                next_steps=("Review protocol",),
                refs=("src/sk8r/handoff/protocol.py",),
                notes="Large body text" * 50,
                now=t1,
            )
            second = service.create(
                from_actor="gpt-6.3-astra",
                to_actor="gemini-4-neon",
                summary="Locked Slice 2 criteria",
                next_steps=("Implement workspace status",),
                now=t2,
            )

            self.assertEqual(service.count_open(), 2)
            summaries = service.list_summaries()
            self.assertEqual([s.handoff_id for s in summaries], [second.handoff_id, first.handoff_id])
            self.assertIsInstance(summaries[0], HandoffSummary)
            self.assertFalse(hasattr(summaries[0], "notes"))

            first_file = root / ".sk8r" / "handoffs" / f"{first.handoff_id}.md"
            first_file.write_text(
                first_file.read_text(encoding="utf-8") + "\n" + ("X" * 200000),
                encoding="utf-8",
            )
            self.assertEqual(service.count_open(), 2)
            self.assertEqual(len(service.list_summaries(to_actor="claude-opus-5-5")), 1)
            with self.assertRaises(HandoffError):
                service.read(first.handoff_id)

            closed = service.close(second.handoff_id, status="done")
            self.assertEqual(closed.status, "done")
            self.assertEqual(service.count_open(), 1)
            with self.assertRaises(HandoffError):
                service.close(second.handoff_id, status="claimed")
            with self.assertRaises(HandoffError):
                validate_handoff_id("../escape")

    def test_handoff_local_mode_isolation_and_symlink_rejection(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            state = Path(tmp) / "state"
            root.mkdir()
            storage = MarkdownHandoffStorage(root, state_dir=state, local_mode=True)
            service = HandoffService(storage)
            created = service.create(from_actor="gemini-4-neon", summary="Local-only handoff")

            self.assertEqual(list(root.iterdir()), [])
            expected = state / ".sk8r" / "handoffs" / f"{created.handoff_id}.md"
            self.assertTrue(expected.is_file())
            self.assertEqual(service.read(created.handoff_id).summary, "Local-only handoff")

            outside = Path(tmp) / "outside.md"
            outside.write_text("---\nid: 20261223T100000Z-abcdef01\n---\n", encoding="utf-8")
            link_path = state / ".sk8r" / "handoffs" / "20261223T100000Z-abcdef01.md"
            try:
                os.symlink(outside, link_path)
            except (OSError, NotImplementedError):
                return
            with self.assertRaises(SymlinkRefusedError):
                service.list_summaries()

    def test_cli_handoff_write_list_latest_read_and_close(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            state = Path(tmp) / "state"
            root.mkdir()
            base = ["--project", str(root), "--state-dir", str(state), "--json"]

            code, out, err = _run_cli(
                [
                    *base,
                    "handoff",
                    "write",
                    "--from",
                    "gemini-4-neon",
                    "--to",
                    "claude-opus-5-5",
                    "--summary",
                    "Slice 2 ready",
                    "--next",
                    "Review PR",
                    "--ref",
                    "src/sk8r/handoff/",
                ]
            )
            self.assertEqual(code, EXIT_OK, err)
            created = json.loads(out)
            hid = created["handoff_id"]
            self.assertEqual(created["status"], "open")
            self.assertEqual(created["next_steps"], ["Review PR"])

            code, out, err = _run_cli([*base, "handoff", "list", "--status", "open"])
            self.assertEqual(code, EXIT_OK, err)
            listed = json.loads(out)["handoffs"]
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["handoff_id"], hid)
            self.assertNotIn("notes", listed[0])

            code, out, err = _run_cli([*base, "handoff", "latest", "--to", "claude-opus-5-5"])
            self.assertEqual(code, EXIT_OK, err)
            latest = json.loads(out)
            self.assertTrue(latest["found"])
            self.assertEqual(latest["handoff"]["handoff_id"], hid)

            code, out, err = _run_cli([*base, "handoff", "read", hid])
            self.assertEqual(code, EXIT_OK, err)
            self.assertEqual(json.loads(out)["summary"], "Slice 2 ready")

            code, out, err = _run_cli([*base, "handoff", "close", hid, "--status", "superseded"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertEqual(json.loads(out)["status"], "superseded")

            code, _, _ = _run_cli([*base, "handoff", "list", "--limit", "0"])
            self.assertEqual(code, EXIT_USAGE)

            code, _, _ = _run_cli([*base, "handoff", "read", "20261223T000000Z-deadbeef"])
            self.assertEqual(code, EXIT_ERROR)

    def test_handoff_ignores_non_handoff_md_wraps_utf8_preserves_notes_and_checks_snapshot(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            state = Path(tmp) / "state"
            root.mkdir()
            storage = MarkdownHandoffStorage(root, state_dir=state)
            service = HandoffService(storage)

            created = service.create(
                from_actor="gemini-4-neon",
                summary="Roundtrip notes",
                next_steps=("step1",),
                notes="Context:\n## Next Steps\n- not a real step\n## Refs\n- not a ref",
            )
            reloaded = service.read(created.handoff_id)
            self.assertEqual(reloaded.next_steps, ("step1",))
            self.assertIn("## Next Steps", reloaded.notes)
            self.assertEqual(reloaded.refs, ())

            handoffs_dir = root / ".sk8r" / "handoffs"
            (handoffs_dir / "README.md").write_text("# Handoffs folder\n", encoding="utf-8")
            self.assertEqual(service.count_open(), 1)
            self.assertEqual(len(service.list_summaries()), 1)

            with self.assertRaises(ConcurrentChangeError):
                storage.write(created)

            bad_utf8 = handoffs_dir / "20261223T090000Z-deadbeef.md"
            bad_utf8.write_bytes(b"\xff\xfe\xfd")
            with self.assertRaises(HandoffError):
                service.count_open()


if __name__ == "__main__":
    unittest.main()
