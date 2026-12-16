import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

from sk8r.config import ConfigError, PackSettings, parse_config
from sk8r.plan import next_tasks, parse_plan


def config(**extra):
    return parse_config(dict(schema_version=1, project={"name": "demo"}, **extra), source=Path("sk8r.toml"))


class SettingsTests(unittest.TestCase):
    def test_defaults_and_teammates(self):
        settings = config(teammates={"sol": {"display_name": "Sol", "maker": "OpenAI", "model": "gpt-6.1-sol"}})
        self.assertEqual(str(settings.project.plan), "TODO.md")
        self.assertEqual(settings.pack.max_bytes, 10000)
        self.assertEqual(settings.teammates["sol"].model, "gpt-6.1-sol")

    def test_errors_collected(self):
        with self.assertRaises(ConfigError) as caught:
            config(
                pack={"max_bytes": True, "next_tasks": -1, "next_task": 3, "phase_prefixes": [""]},
                teammates={"bad.id": {"display_nam": "x", "maker": 4}},
            )
        locations = {issue.location for issue in caught.exception.issues}
        self.assertTrue(
            {
                "pack.max_bytes",
                "pack.next_tasks",
                "pack.next_task",
                "pack.phase_prefixes[1]",
                "teammates.bad.id",
            }.issubset(locations)
        )
        self.assertIn("did you mean 'next_tasks'", str(caught.exception))

    def test_paths(self):
        for key in ("plan", "pack", "pack_rules"):
            for value in ("../outside", "/absolute", "C:/drive", ""):
                with self.subTest(key=key, value=value), self.assertRaises(ConfigError):
                    parse_config({"schema_version": 1, "project": {"name": "x", key: value}}, source=Path("x"))

    def test_pack_types_and_ranges(self):
        for key in ("max_bytes", "recent_commits", "next_tasks", "next_tasks_each"):
            for value in (-1, True, "5", 1.5):
                with self.subTest(key=key, value=value), self.assertRaises(ConfigError):
                    config(pack={key: value})
        for value in (
            {"start_marker": ""},
            {"end_marker": 3},
            {"phase_prefixes": "Phase"},
            {"phase_prefixes": []},
            {"start_marker": "same", "end_marker": "same"},
        ):
            with self.subTest(value=value), self.assertRaises(ConfigError):
                config(pack=value)


class PlanTests(unittest.TestCase):
    def test_realistic_crlf(self):
        lines = [
            "## Before Phase 1",
            "- [X] Design approved",
            "## Phase 1: run kit (S-M overall)",
            "- [x] Foundation",
            "  - [ ] supporting detail",
            "```python",
            "- [ ] fake",
            "````",
            "* [ ] Unicode café · `assigned_to: gpt-6.1-sol` · `branch: phase-2-status`",
            "## Decisions",
            "+ [ ] Outside · `branch: orphan`",
            "~~~ example",
            "## Phase fake",
            "- [ ] fake",
            "~~~",
            "## Phase 2: context pack",
            "- [ ] Next",
            "- [ ] More",
        ]
        text = "\r\n".join(lines)
        settings = config(teammates={"sol": {"display_name": "Sol", "maker": "OpenAI", "model": "gpt-6.1-sol"}})
        plan = parse_plan(text, settings)
        self.assertEqual(plan.progress, (2, 5))
        current = plan.current_phase
        self.assertEqual(current and current.title, "Phase 1: run kit (S-M overall)")
        self.assertEqual(plan.tasks[2].parent_line, 4)
        self.assertEqual(plan.tasks[3].text, "Unicode café")
        self.assertEqual([task.line for task in next_tasks(plan, settings.pack)], [9, 17, 18])
        self.assertEqual(
            [(w.code, w.line) for w in plan.warnings], [("uncounted-tasks", 10), ("lock-without-assignee", 11)]
        )
        task: Any = plan.tasks[0]  # untyped, so the type checker allows the assignment the dataclass rejects
        with self.assertRaises(FrozenInstanceError):
            task.text = "changed"

    def test_all_warnings_and_matching(self):
        settings = config(teammates={"sol": {"display_name": "Sol", "maker": "OpenAI"}})
        plan = parse_plan(
            "## Phase 1\n- [ ] A · `assigned_to: sol` `branch: shared` `branch: ignored`\n## Other\n- [ ] B · `assigned_to: unknown` `branch: shared`\n- [X] C · `branch: old`",
            settings,
        )
        self.assertEqual(
            [(w.code, w.line) for w in plan.warnings],
            [
                ("duplicate-field", 2),
                ("duplicate-branch", 2),
                ("uncounted-tasks", 3),
                ("unknown-teammate", 4),
                ("duplicate-branch", 4),
                ("lock-without-assignee", 5),
                ("completed-lock", 5),
            ],
        )
        self.assertEqual(plan.tasks[0].field("branch"), "shared")

    def test_retired_teammate_warns_only_for_open_tasks(self):
        settings = config(teammates={"sol": {"display_name": "Sol", "maker": "OpenAI"}})
        plan = parse_plan(
            "## Phase 10\n"
            "- [x] **10.2 Workspace core (M)** · `assigned_to: gpt-6.1-sol`\n"
            "- [x] **10.3 Projects (M)** · `assigned_to: gpt-6.1-sol`\n"
            "- [ ] Follow-up · `assigned_to: gpt-6.1-sol`\n",
            settings,
        )
        self.assertEqual([(w.code, w.line) for w in plan.warnings], [("unknown-teammate", 4)])

    def test_limits_and_empty_phases(self):
        plan = parse_plan(
            "## Before Phase 1\n## Phase 1\n- [ ] A\n- [ ] B\n- [ ] C · `assigned_to: sol`\n- [ ] D · `assigned_to: sol`",
            config(),
        )
        current = plan.current_phase
        self.assertEqual(current and current.title, "Phase 1")
        self.assertFalse(plan.warnings)
        self.assertEqual([t.text for t in next_tasks(plan, PackSettings(next_tasks=3, next_tasks_each=1))], ["A", "C"])
        self.assertEqual(next_tasks(plan, PackSettings(next_tasks=0)), ())
        self.assertEqual(parse_plan("", config()).progress, (0, 0))

    def test_fence_lengths_and_fields(self):
        plan = parse_plan(
            "## Phase 1\n````text\n```\n- [ ] hidden\n````\n- [ ] Keep `x: y` · `custom: café`\n~~~\n- [ ] hidden\n~~~~\n- [x] Done",
            config(),
        )
        self.assertEqual([t.line for t in plan.tasks], [6, 10])
        self.assertEqual(plan.tasks[0].text, "Keep `x: y`")
        self.assertEqual(plan.tasks[0].field("custom"), "café")
        self.assertIsNone(parse_plan("## Phase 1\n- [x] Done", config()).current_phase)

    def test_uncounted_warning_points_to_first_section_with_top_level_tasks(self):
        plan = parse_plan(
            "## Phase 1\n- [x] Done\n## Example\n~~~\n- [ ] Hidden\n~~~\n  - [ ] Indented\n"
            '## Say "hello"\n- [x] Omitted\n## Later\n- [ ] Also omitted\n',
            config(),
        )
        (warning,) = plan.warnings
        self.assertEqual((warning.code, warning.line), ("uncounted-tasks", 8))
        self.assertIn('## Say "hello"', warning.message)
        self.assertIn(r'add "Say \"hello\"" to pack.phase_prefixes', warning.message)

    def test_plain_plan_uses_preamble_and_sections_in_source_order(self):
        plan = parse_plan(
            "# Plan\n- [x] First\n## Phase empty\n## Next\n- [ ] Second\n  - [ ] Detail\n## Later\n- [ ] Third\n",
            config(),
        )
        self.assertEqual(
            [(phase.title, phase.line, phase.progress) for phase in plan.phases],
            [("Tasks", 2, (1, 1)), ("Next", 4, (0, 1)), ("Later", 7, (0, 1))],
        )
        self.assertEqual(plan.current_phase, plan.phases[1])
        self.assertEqual([task.text for task in next_tasks(plan, config().pack)], ["Second", "Third"])
        self.assertEqual(
            [(task.text, task.phase_line) for task in plan.phases[1].tasks], [("Second", 4), ("Detail", 4)]
        )
        self.assertFalse(plan.warnings)

    def test_inline_code_and_fence_indentation(self):
        for opening in ("```sk8r run``` is the command", "    ```", "\t```"):
            with self.subTest(opening=opening):
                plan = parse_plan("## Phase 1\n" + opening + "\n- [ ] Visible", config())
                self.assertEqual([t.text for t in plan.tasks], ["Visible"])
        for opening, closing in [("   ```python", "   ```"), ("~~~ info`code`", "~~~")]:
            plan = parse_plan("## Phase 1\n" + opening + "\n- [ ] Hidden\n" + closing + "\n- [ ] Visible", config())
            self.assertEqual([t.text for t in plan.tasks], ["Visible"])

    def test_only_lf_separates_lines(self):
        plan = parse_plan("## Phase 1\r\nprose\fmore\u2028text\r\n- [ ] A\fdetail\u2028end\r\n- [ ] B", config())
        self.assertEqual([(t.line, t.text) for t in plan.tasks], [(3, "A\fdetail\u2028end"), (4, "B")])

    def test_unassigned_group_is_distinct_from_named_teammate(self):
        plan = parse_plan(
            "## Phase 1\n- [ ] A\n- [ ] B\n- [ ] C · `assigned_to: unassigned`\n- [ ] D · `assigned_to: unassigned`",
            config(),
        )
        self.assertIsNone(plan.tasks[0].assignee)
        self.assertEqual(plan.tasks[2].assignee, "unassigned")
        self.assertEqual([t.text for t in next_tasks(plan, PackSettings(next_tasks_each=1))], ["A", "C"])
        self.assertFalse(plan.warnings)

    def test_heading_scope_and_tab_nested_tasks(self):
        plan = parse_plan(
            "- [ ] Outside · `branch: orphan`\n##Phase 1\n- [ ] Still outside\n# Phase 1\n- [ ] Also outside\n## Phase 2\n- [ ] Parent\n\t- [ ] Child\n### Detail\n- [ ] Detail task · `assigned_to: anyone`",
            config(),
        )
        self.assertEqual(plan.progress, (0, 2))
        self.assertEqual([t.text for t in next_tasks(plan, config().pack)], ["Parent", "Detail task"])
        self.assertEqual(plan.tasks[4].parent_line, 7)
        self.assertFalse(plan.tasks[4].top_level)
        self.assertEqual(
            [(w.code, w.line) for w in plan.warnings], [("lock-without-assignee", 1), ("uncounted-tasks", 1)]
        )
