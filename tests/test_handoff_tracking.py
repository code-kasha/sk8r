"""Tracking saved handoffs without writing to the projects."""

import os
from datetime import date
from unittest.mock import patch

from support import TempDirTestCase, run_cli, symlink_or_skip

from sk8r.handoff import HandoffError, parse_tracked_handoff
from sk8r.handoff_tracking import HandoffRecord, parse_records
from sk8r.safewrite import replace_file

HANDOFF = """\
# Travel review
**Handoff ID:** travel-1

## Issue 3: Check the photos
- **Description:** Review the photo selection.
- **Recommended action:** Choose the cover.
- **Check first:** Confirm the budget.
- **Status:** open
- **Result:**
"""


class TrackTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "workspace"
        self.directory = self.root / ".workspace"
        self.directory.mkdir(parents=True)
        self.map = self.directory / "workspace.toml"
        self.map.write_text('[projects."travel.blog"]\npath = "travel"\n', encoding="utf-8")
        self.record = self.directory / "handoffs.toml"
        self.project = self.root / "travel"
        self.project.mkdir()
        self.handoff = self.project / "HANDOFF.md"
        self.handoff.write_text(HANDOFF, encoding="utf-8")

    def track(
        self, *extra: str, key: str = "travel.blog", why: str = 'Review "photos" — André'
    ) -> tuple[int, str, str]:
        return run_cli("handoff", "track", key, "--why", why, "--project", str(self.root), *extra)

    def test_track_repeat_and_explicitly_replace(self):
        original = self.handoff.read_bytes()
        self.assertEqual(self.track(), (0, "Handoff tracked.\n", ""))
        recorded = self.record.read_bytes()
        self.assertEqual(
            parse_records(recorded),
            {"travel.blog": HandoffRecord("travel-1", date.today(), 'Review "photos" — André', (3,))},
        )
        self.assertEqual(self.handoff.read_bytes(), original)
        with patch("sk8r.handoff_tracking.replace_file") as write:
            self.assertEqual(self.track(why="Changed reason"), (0, "Handoff already tracked.\n", ""))
            write.assert_not_called()
        self.handoff.write_text(HANDOFF.replace("travel-1", "travel-2").replace("Issue 3", "Issue 7"), encoding="utf-8")
        code, _, err = self.track()
        self.assertEqual(code, 1)
        self.assertIn("--replace", err)
        self.assertEqual(self.record.read_bytes(), recorded)
        self.assertEqual(self.track("--replace", why="New review")[0], 0)
        self.assertEqual(
            parse_records(self.record.read_bytes()),
            {"travel.blog": HandoffRecord("travel-2", date.today(), "New review", (7,))},
        )

    def test_nearest_map_in_a_nested_workspace_and_explicit_other_workspace(self):
        inner = self.root / "studio"
        directory = inner / ".workspace"
        directory.mkdir(parents=True)
        (directory / "workspace.toml").write_bytes(self.map.read_bytes())
        (inner / "travel").mkdir()
        (inner / "travel" / "HANDOFF.md").write_text(HANDOFF.replace("travel-1", "studio-1"), encoding="utf-8")
        cwd = inner / "planning"
        cwd.mkdir()
        before = os.getcwd()
        try:
            os.chdir(cwd)
            self.assertEqual(run_cli("handoff", "track", "travel.blog", "--why", "Studio photos")[0], 0)
            self.assertFalse(self.record.exists())
            self.assertEqual(self.track()[0], 0)
        finally:
            os.chdir(before)
        self.assertEqual(
            parse_records((directory / "handoffs.toml").read_bytes())["travel.blog"].handoff_id, "studio-1"
        )
        self.assertEqual(parse_records(self.record.read_bytes())["travel.blog"].handoff_id, "travel-1")

    def test_invalid_inputs_leave_workspace_untouched(self):
        self.assertEqual(self.track(key="unknown")[0], 1)
        self.assertEqual(self.track(why="two\nlines")[0], 1)
        self.handoff.write_bytes(b"\xff")
        self.assertIn("UTF-8", self.track()[2])
        self.handoff.write_text(HANDOFF.replace("**Handoff ID:** travel-1\n", ""), encoding="utf-8")
        self.assertIn("Handoff ID", self.track()[2])
        self.assertFalse(self.record.exists())

    def test_duplicate_project_destinations_and_outside_paths_are_refused(self):
        original = self.map.read_bytes()
        self.map.write_bytes(original + b'[projects.duplicate]\npath = "./travel"\n')
        self.assertIn("duplicate", self.track()[2])
        self.map.write_bytes(original + b'[projects.outside]\npath = "../outside"\n')
        self.assertIn("outside", self.track()[2])
        self.assertFalse(self.record.exists())

    def test_project_cannot_escape_through_link(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        symlink_or_skip(self, self.root / "escape", outside)
        self.map.write_bytes(b'[projects."travel.blog"]\npath = "escape"\n')
        self.assertIn("outside", self.track()[2])
        self.assertFalse(self.record.exists())

    def test_workspace_record_link_is_refused(self):
        target = self.tmp / "outside.toml"
        target.write_bytes(b"schema_version = 1\n")
        symlink_or_skip(self, self.record, target, directory=False)
        self.assertIn("is a link", self.track()[2])
        self.assertEqual(target.read_bytes(), b"schema_version = 1\n")

    def test_refuses_nonregular_and_linked_handoff_files(self):
        self.handoff.unlink()
        self.handoff.mkdir()
        self.assertIn("regular file", self.track()[2])
        self.handoff.rmdir()
        target = self.project / "other.md"
        target.write_text(HANDOFF, encoding="utf-8")
        symlink_or_skip(self, self.handoff, target, directory=False)
        self.assertIn("regular file", self.track()[2])
        self.assertFalse(self.record.exists())

    def test_failed_tracking_leaves_the_saved_handoff_available_for_retry(self):
        saved = self.handoff.read_bytes()
        with patch("sk8r.safewrite.os.replace", side_effect=OSError("failed")):
            self.assertIn("could not be written", self.track()[2])
        self.assertEqual(self.handoff.read_bytes(), saved)
        self.assertFalse(self.record.exists())
        self.assertEqual(list(self.directory.glob("*.tmp")), [])
        self.assertEqual(self.track()[0], 0)

    def test_conflicting_record_edit_is_preserved(self):
        external = b"schema_version = 1\n# Changed by another writer\n"

        def competing_write(target, old, new):
            target.write_bytes(external)
            replace_file(target, old, new)

        with patch("sk8r.handoff_tracking.replace_file", side_effect=competing_write):
            self.assertIn("changed while sk8r was working", self.track()[2])
        self.assertEqual(self.record.read_bytes(), external)

    def test_unknown_record_version_is_preserved(self):
        existing = b"schema_version = 2\n"
        self.record.write_bytes(existing)
        self.assertIn("schema_version", self.track()[2])
        self.assertEqual(self.record.read_bytes(), existing)

    def test_tracked_issue_requires_a_result_to_settle_and_can_reopen(self):
        self.assertEqual(parse_tracked_handoff(HANDOFF).issues, {3: False})
        for status in ("done", "DROPPED."):
            with self.subTest(status=status):
                finished = HANDOFF.replace("**Status:** open", f"**Status:** {status}")
                self.assertEqual(parse_tracked_handoff(finished).issues, {3: False})
                with_result = finished.replace("**Result:**", "**Result:** The cover is ready.")
                self.assertEqual(parse_tracked_handoff(with_result).issues, {3: True})
                self.assertEqual(parse_tracked_handoff(with_result.replace(status, "open")).issues, {3: False})

    def test_malformed_numbered_issues_cannot_be_tracked(self):
        issue = HANDOFF[HANDOFF.index("## Issue") :]
        for raw in (
            HANDOFF + issue,
            HANDOFF.replace("Issue 3", "Issue 0"),
            HANDOFF.replace("## Issue 3: Check the photos", "## Issue 3:"),
            HANDOFF.replace("- **Check first:** Confirm the budget.\n", ""),
            HANDOFF + "- **Result:** A second result",
        ):
            with self.subTest(raw=raw), self.assertRaises(HandoffError):
                parse_tracked_handoff(raw)
