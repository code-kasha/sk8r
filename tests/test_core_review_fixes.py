"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Carbon (High), Gemini Helium (High), GPT-6.3 Astra
Date: 2026-12-23
Docs: src/sk8r/docs/INDEX.md
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from sk8r.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE
from sk8r.cli import main as cli_main
from sk8r.core.doctor import Doctor
from sk8r.core.errors import LockBusyError
from sk8r.core.project import Project
from sk8r.core.records.pulse_format import (
    collect_pulse_warnings,
    extract_preserved_pulse_lines,
    parse_pulse_block,
    parse_task_statuses,
)
from sk8r.core.safewrite.lock import WorkspaceLock, inspect_lock_file
from sk8r.core.setup.models import PlannedAction, SetupContext, SetupStep
from sk8r.core.undo import UndoStore


class CoreReviewFixesTests(unittest.TestCase):
    def test_undo_plan_blocks_dir_created_when_newer_deleted_child_restores(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            state = Path(tmp) / "state"
            root.mkdir()
            project = Project(root, state_dir=state)

            project.writer.ensure_dir("sub")
            (root / "sub" / "ext.txt").write_text("external\n", encoding="utf-8")
            project.writer.remove_file("sub/ext.txt")

            plan = project.undo.plan_undo()
            by_kind = {item.record.kind: item for item in plan.items}
            self.assertTrue(by_kind["deleted"].will_undo)
            self.assertFalse(by_kind["dir_created"].will_undo)

    def test_pulse_ignores_plain_english_checkbox_words_and_multiline_html_comments(self) -> None:
        todo_text: str = (
            "# Plan\n\n"
            "## Pulse\n"
            "<!--\n"
            "- stale commented item\n"
            "-->\n"
            "- In progress:\n"
            "  - Add logout\n"
            "- Next: Add logout\n\n"
            "## Tasks\n"
            "- [x] Add login\n"
            "- [ ] Add logout\n"
            "- [x] T1 Finish setup\n"
        )
        found, in_progress, next_step, _ = parse_pulse_block(todo_text)
        self.assertTrue(found)
        self.assertEqual(in_progress, ("Add logout",))
        self.assertEqual(next_step, "Add logout")

        statuses = parse_task_statuses(todo_text)
        self.assertNotIn("Add", statuses)
        self.assertTrue(statuses.get("T1"))
        warnings = collect_pulse_warnings("TODO.md", in_progress, next_step, statuses)
        self.assertEqual(warnings, [])

        real_warnings = collect_pulse_warnings("TODO.md", ("T1",), "T1", statuses)
        codes = {w.code for w in real_warnings}
        self.assertIn("next_finished", codes)
        self.assertIn("in_progress_finished", codes)

        pulse_lines: list[str] = [str(line) for line in todo_text.splitlines()]
        preserved = extract_preserved_pulse_lines(pulse_lines)
        self.assertIn("- stale commented item", preserved)

    def test_doctor_respects_local_mode_config_and_setup_ensure_dir_records_undo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            state = Path(tmp) / "state"
            root.mkdir()
            state.mkdir()

            (root / "sk8r.toml").write_text("not valid toml [[[", encoding="utf-8")
            (state / "sk8r.toml").write_text(
                "schema_version = 1\n[project]\nmode = \"local\"\nplan = \"TODO.md\"\n",
                encoding="utf-8",
            )
            local_project = Project(root, state_dir=state, local_mode=True)
            report = local_project.doctor.run(quick=True)
            self.assertEqual([f for f in report.broken if f.code.startswith("config.")], [])

            proj2_root = Path(tmp) / "proj2"
            proj2_state = Path(tmp) / "state2"
            proj2_root.mkdir()
            proj2 = Project(proj2_root, state_dir=proj2_state)

            def _plan_dir(ctx: SetupContext) -> list[PlannedAction]:
                _ = ctx
                return [
                    PlannedAction(
                        step_id="custom.dir",
                        owner="custom",
                        description="Create custom dir",
                        kind="ensure_dir",
                        relative_path="generated_dir",
                    )
                ]

            proj2.setup.register_step(SetupStep("custom.dir", "custom", "Custom dir", _plan_dir))
            plan = proj2.setup.plan_setup(mode="project")
            proj2.setup.apply_setup(plan, confirmed=True)
            self.assertTrue((proj2_root / "generated_dir").is_dir())
            active, _ = proj2.undo.load_active_records()
            dir_records = [rec for rec in active if rec.kind == "dir_created" and rec.relative_path == "generated_dir"]
            self.assertEqual(len(dir_records), 1)

            rerun_plan = proj2.setup.plan_setup(mode="project")
            proj2.setup.apply_setup(rerun_plan, confirmed=True)
            active_after, _ = proj2.undo.load_active_records()
            dir_records_after = [
                rec for rec in active_after if rec.kind == "dir_created" and rec.relative_path == "generated_dir"
            ]
            self.assertEqual(len(dir_records_after), 1)

    def test_undo_resolve_cli_unblocks_path_and_history_index_follows_the_file(self) -> None:
        def run_cli(argv: list[str]) -> tuple[int, dict[str, object]]:
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with redirect_stdout(out_buf), redirect_stderr(err_buf):
                code = cli_main(argv)
            raw = out_buf.getvalue() or err_buf.getvalue()
            return code, json.loads(raw)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "proj"
            state = Path(tmp) / "state"
            root.mkdir()
            project = Project(root, state_dir=state)
            first = project.writer.write_text("note.txt", "v1")
            project.writer.write_text("note.txt", "v2")
            project.writer.write_text("note.txt", "v3")

            fresh_undo = UndoStore(root, state_dir=state, writer=project.writer)
            self.assertIsNone(fresh_undo.record_receipt(first))
            self.assertEqual(fresh_undo._id_index.full_scans, 1)
            before = project.undo._id_index.full_scans
            project.writer.write_text("note.txt", "v4")
            project.writer.write_text("note.txt", "v5")
            self.assertEqual(project.undo._id_index.full_scans, before)
            fresh_undo._id_index.sync(fresh_undo.history_file)
            fresh_undo._id_index.sync(fresh_undo.history_file)
            self.assertEqual(fresh_undo._id_index.full_scans, 1)

            fresh_undo.history_file.write_text("", encoding="utf-8")
            self.assertEqual(fresh_undo._id_index.sync(fresh_undo.history_file), set())
            self.assertEqual(fresh_undo._id_index.full_scans, 2)

            eof_rec = json.dumps(
                {
                    "type": "change",
                    "record_id": "wr-no-nl",
                    "sequence_ns": 1,
                    "relative_path": "note.txt",
                    "kind": "created",
                    "before_sha256": None,
                    "after_sha256": "a" * 64,
                    "backup_name": None,
                    "command": "sk8r",
                    "committed": True,
                }
            )
            fresh_undo.history_file.write_text(eof_rec, encoding="utf-8")
            self.assertIn("wr-no-nl", fresh_undo._id_index.sync(fresh_undo.history_file))

            mismatch_marker = state / "unfinished" / "recovery-mismatch-a.json"
            mismatch_marker.parent.mkdir(parents=True, exist_ok=True)
            mismatch_marker.write_text(
                json.dumps(
                    {
                        "type": "unrecorded_mutation",
                        "record_id": "wr-rec-1",
                        "relative_path": "note.txt",
                        "kind": "modified",
                    }
                ),
                encoding="utf-8",
            )
            valid_markers, corrupt_markers = project.undo.list_recovery_markers()
            self.assertEqual(valid_markers, ())
            self.assertIn(mismatch_marker.resolve(), corrupt_markers)
            mismatch_marker.unlink()

            marker_path = state / "unfinished" / "recovery-wr-rec-1.json"
            marker_path.parent.mkdir(parents=True, exist_ok=True)
            marker_path.write_text(
                json.dumps(
                    {
                        "type": "unrecorded_mutation",
                        "record_id": "wr-rec-1",
                        "relative_path": "note.txt",
                        "kind": "modified",
                        "committed": True,
                        "primary_recorded": False,
                        "reason": "disk full",
                    }
                ),
                encoding="utf-8",
            )
            common = ["--project", str(root), "--state-dir", str(state), "--json"]
            code, dry = run_cli([*common, "undo", "resolve", "--dry-run"])
            self.assertEqual(code, EXIT_OK)
            self.assertTrue(dry["dry_run"])
            self.assertEqual(dry["cleared_ids"], [])
            self.assertTrue(marker_path.exists())

            code, _ = run_cli([*common, "undo", "resolve"])
            self.assertEqual(code, EXIT_USAGE)
            self.assertTrue(marker_path.exists())

            code, _ = run_cli([*common, "undo", "resolve", "--id", "../escape", "--yes"])
            self.assertEqual(code, EXIT_ERROR)

            code, cleared = run_cli([*common, "undo", "resolve", "--id", "wr-rec-1", "--yes"])
            self.assertEqual(code, EXIT_OK)
            self.assertEqual(cleared["cleared_ids"], ["wr-rec-1"])
            self.assertFalse(marker_path.exists())
            doc_codes = {f.code for f in Doctor(root, state_dir=state).run(quick=True).broken}
            self.assertNotIn("undo.unresolved_recovery", doc_codes)

    def test_os_lock_releases_immediately_after_subprocess_hard_kill(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "state" / "locks" / "write.lock"
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    (
                        "import sys, time; from pathlib import Path; "
                        "from sk8r.core.safewrite.lock import WorkspaceLock; "
                        "lock = WorkspaceLock(Path(sys.argv[1]), timeout_seconds=0.0); "
                        "lock.acquire(); print('READY', flush=True); time.sleep(30)"
                    ),
                    str(lock_path),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")},
            )
            try:
                assert proc.stdout is not None
                self.assertEqual(proc.stdout.readline().strip(), "READY")
                with self.assertRaises(LockBusyError) as sub_ctx:
                    WorkspaceLock(lock_path, timeout_seconds=0.0).acquire()
                self.assertEqual(sub_ctx.exception.details.get("pid"), proc.pid)
                proc.kill()
                proc.wait(timeout=10)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=10)
                if proc.stdout is not None:
                    proc.stdout.close()
                if proc.stderr is not None:
                    proc.stderr.close()
            self.assertEqual(inspect_lock_file(lock_path)["state"], "stale_pid")
            with WorkspaceLock(lock_path, timeout_seconds=0.0):
                self.assertEqual(inspect_lock_file(lock_path)["pid"], os.getpid())


if __name__ == "__main__":
    unittest.main()
