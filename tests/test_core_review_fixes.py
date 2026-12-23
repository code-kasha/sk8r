"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Carbon (High), Gemini Helium (High)
Date: 2026-12-23
Docs: src/sk8r/docs/INDEX.md
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sk8r.core.project import Project
from sk8r.core.records.pulse_format import (
    collect_pulse_warnings,
    extract_preserved_pulse_lines,
    parse_pulse_block,
    parse_task_statuses,
)
from sk8r.core.setup.models import PlannedAction, SetupContext, SetupStep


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


if __name__ == "__main__":
    unittest.main()
