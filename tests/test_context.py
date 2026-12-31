"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/context.md
"""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from sk8r.cli import EXIT_OK, EXIT_USAGE, main
from sk8r.context import (
    CONTEXT_OMISSION_REASONS,
    CONTEXT_OMISSION_SECTIONS,
    MAX_PLAN_READ_BYTES,
    ContextOptions,
    build_project_context,
    context_to_dict,
    validate_context_options,
)
from sk8r.core.project import Project
from sk8r.handoff import open_handoff_service


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _snapshot_tree_hashes(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    snap: dict[str, str] = {}
    for item in sorted(root.rglob("*")):
        rel = item.relative_to(root).as_posix()
        if item.is_file():
            snap[rel] = hashlib.sha256(item.read_bytes()).hexdigest()
        elif item.is_dir():
            snap[rel] = "<dir>"
    return snap


def _init_repo_with_policy(root: Path) -> None:
    _git(root, "init")
    _git(root, "config", "user.name", "Tester")
    _git(root, "config", "user.email", "tester@example.com")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    (root / "sk8r.toml").write_text(
        'schema_version = 1\n\n'
        '[project]\nname = "demo-proj"\nkind = "code"\nrecords_branch = "main"\n\n'
        '[agents]\nleads = ["lead-1"]\nagreement = "AGENTS.md"\n\n'
        '[teammates.lead-1]\ndisplay_name = "Lead One"\nmodel = "lead-1"\nrole = "Lead"\n\n'
        '[teammates.builder]\ndisplay_name = "Builder"\nmodel = "builder-1"\nrole = "Impl"\n',
        encoding="utf-8",
    )
    _git(root, "add", "AGENTS.md", "sk8r.toml")
    _git(root, "commit", "-m", "init policy")


class ContextEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_context_briefing_full_project_and_json_cli(self) -> None:
        root, state = self.base / "repo", self.base / "state"
        root.mkdir()
        _init_repo_with_policy(root)
        project = Project(root, state_dir=state)
        records = project.records()
        records.update_pulse(in_progress=["T1: Ship context briefing"], next_step="T2: Review output")
        records.append_log("Started context engine milestone.", actor="gemini-4-neon")
        handoffs = open_handoff_service(project)
        opened = handoffs.create(
            from_actor="lead-1", to_actor="builder", summary="Verify context CLI output",
            next_steps=("Run tests",), notes="Private body that must not be hydrated in summary.",
        )
        closed = handoffs.create(from_actor="lead-1", summary="Old closed item")
        handoffs.close(closed.handoff_id, status="done")

        before_root, before_state = _snapshot_tree_hashes(root), _snapshot_tree_hashes(state)
        code, out, err = _run_cli(["--project", str(root), "--state-dir", str(state), "context", "--json"])
        self.assertEqual(code, EXIT_OK, err)
        data = json.loads(out)
        self.assertEqual((data["schema_version"], data["truncated"]), (1, False))
        self.assertNotIn("project_root", data["project"])
        self.assertEqual((data["project"]["name"], data["project"]["records_branch"]), ("demo-proj", "main"))
        self.assertTrue(data["git"]["available"] and len(data["git"]["head_commit"]) == 40)
        self.assertEqual((data["pulse"]["available"], data["pulse"]["state"]), (True, "beating"))
        self.assertEqual(data["pulse"]["in_progress"], ["T1: Ship context briefing"])
        self.assertEqual(data["pulse"]["next_step"], "T2: Review output")
        self.assertEqual((len(data["log"]["entries"]), data["handoffs"]["open_count"]), (1, 1))
        self.assertEqual(data["handoffs"]["items"][0]["handoff_id"], opened.handoff_id)
        self.assertNotIn("Private body", out)
        self.assertTrue(data["team"]["configured"] and data["team"]["verified"])
        self.assertEqual((data["team"]["leads"], data["team"]["total_active"]), (["lead-1"], 2))
        self.assertTrue(data["health"]["available"] and data["health"]["is_healthy"])

        code_txt, out_txt, _ = _run_cli(["--project", str(root), "--state-dir", str(state), "context"])
        self.assertEqual(code_txt, EXIT_OK)
        self.assertTrue(all(s in out_txt for s in ("Project: demo-proj", "Pulse: beating", "Handoffs: 1 open")))
        self.assertEqual(_snapshot_tree_hashes(root), before_root)
        self.assertEqual(_snapshot_tree_hashes(state), before_state)
        self.assertFalse((state / "pulse_notices.json").exists())

        (root / "custom_plan.md").write_text("## Pulse\n- Next: Custom user plan\n", encoding="utf-8")
        user_proj = Project(root, state_dir=state, user_data={"project": {"plan": "custom_plan.md"}})
        user_brief = build_project_context(user_proj)
        self.assertEqual((user_brief.project.plan_path, user_brief.pulse.next_step), ("custom_plan.md", "Custom user plan"))
        self.assertTrue(user_brief.health.is_healthy)

    def test_context_handles_missing_records_and_non_git_gracefully(self) -> None:
        root, state = self.base / "bare-folder", self.base / "missing-state"
        root.mkdir()
        code, out, err = _run_cli(["--project", str(root), "--state-dir", str(state), "context", "--json"])
        self.assertEqual(code, EXIT_OK, err)
        data = json.loads(out)
        self.assertEqual((data["project"]["name"], data["project"]["config_source"]), ("bare-folder", "default"))
        self.assertFalse(data["git"]["available"])
        self.assertIsNone(data["git"]["staged_count"])
        self.assertIsNone(data["git"]["is_worktree"])
        self.assertEqual((data["pulse"]["available"], data["pulse"]["plan_exists"]), (False, False))
        self.assertEqual((data["log"]["available"], data["log"]["log_exists"]), (False, False))
        self.assertTrue(data["handoffs"]["available"] and data["handoffs"]["open_count"] == 0)
        self.assertFalse(data["team"]["configured"])
        omission_pairs = {(o["section"], o["reason"]) for o in data["omissions"]}
        for item in data["omissions"]:
            self.assertIn(item["section"], CONTEXT_OMISSION_SECTIONS)
            self.assertIn(item["reason"], CONTEXT_OMISSION_REASONS)
        expected = {
            ("project", "missing"), ("git", "unavailable"),
            ("pulse", "missing"), ("log", "missing"), ("team", "missing"),
        }
        self.assertTrue(expected.issubset(omission_pairs))
        self.assertEqual(list(root.iterdir()), [])
        self.assertFalse(state.exists())

    def test_context_bounds_output_and_signals_omissions(self) -> None:
        root, state = self.base / "bounded", self.base / "state-bounded"
        root.mkdir()
        _git(root, "init")
        _git(root, "config", "user.name", "Tester")
        _git(root, "config", "user.email", "tester@example.com")
        huge_name = "N" * 5000
        huge_branch = "b" * 5000
        leads_toml = ", ".join(f'"m{i}"' for i in range(1, 35))
        (root / "sk8r.toml").write_text(
            f'schema_version = 1\n\n[project]\nname = "{huge_name}"\nrecords_branch = "{huge_branch}"\n\n'
            f'[agents]\nleads = [{leads_toml}]\n\n'
            '[teammates.m1]\ndisplay_name = "M1"\nmodel = "model-identifier-exceeding-32-characters"\n'
            '[teammates.m2]\ndisplay_name = "M2"\nmodel = "m2"\n'
            '[teammates.m3]\ndisplay_name = "M3"\nmodel = "m3"\n'
            '[teammates.old]\ndisplay_name = "Old"\nactive = false\n',
            encoding="utf-8",
        )
        _git(root, "add", "sk8r.toml")
        _git(root, "commit", "-m", "seed")
        project = Project(root, state_dir=state)
        records = project.records()
        records.update_pulse(
            in_progress=[f"T{i}: " + ("x" * 120) for i in range(1, 8)],
            next_step="Next: " + ("y" * 220),
        )
        with (root / "TODO.md").open("a", encoding="utf-8") as fh:
            fh.write("\n## Tasks\n\n- [x] T1: Done one\n- [x] T2: Done two\n")
        blank_log_lines = [f"- 2026-12-26T00:00:{i:02d}Z | rec-{i} | tester | Entry {i} " + ("z" * 100) for i in range(1, 21)]
        (root / "log.md").write_text("\n\n".join(blank_log_lines) + "\n", encoding="utf-8")
        handoffs = open_handoff_service(project)
        for idx in range(4):
            handoffs.create(from_actor="m1", to_actor="m2", summary=f"Task {idx}")

        brief = build_project_context(
            project,
            options=ContextOptions(
                log_limit=4, handoff_limit=2, health_limit=1, pulse_item_limit=2,
                teammate_limit=2, max_line_chars=32, to_actor="m2",
            ),
        )
        self.assertTrue(brief.truncated)
        self.assertLessEqual(len(brief.project.name), 32)
        self.assertIsNone(brief.project.records_branch)
        assert brief.git.head_commit is not None
        self.assertEqual(len(brief.git.head_commit), 40)
        self.assertEqual(brief.team.teammates[0].model, "model-identifier-exceeding-32-characters")
        self.assertEqual(len(brief.team.leads), 2)
        self.assertEqual((len(brief.pulse.in_progress), brief.pulse.total_in_progress), (2, 7))
        self.assertEqual((len(brief.log.entries), brief.log.has_more), (4, True))
        self.assertEqual((brief.handoffs.open_count, len(brief.handoffs.items), brief.handoffs.omitted_count), (4, 2, 2))
        reasons = {(o.section, o.reason) for o in brief.omissions}
        expected = {
            ("project", "truncated"), ("pulse", "truncated"), ("log", "truncated"),
            ("handoffs", "truncated"), ("team", "truncated"), ("team", "omitted"),
            ("team", "unverified"), ("health", "truncated"),
        }
        self.assertTrue(expected.issubset(reasons))

        (root / "TODO.md").write_text(("a" * (MAX_PLAN_READ_BYTES + 200)) + "\n## Pulse\n- Next: Late\n", encoding="utf-8")
        bad_handoff_dir = root / ".sk8r" / "handoffs"
        (bad_handoff_dir / "20261226T000000Z-deadbeef.md").write_text("not valid frontmatter\n", encoding="utf-8")
        edge_brief = build_project_context(project, options=ContextOptions(log_limit=0, include_health=False))
        self.assertEqual((edge_brief.pulse.available, edge_brief.pulse.state, edge_brief.pulse.truncated), (False, "truncated", True))
        self.assertIsNone(edge_brief.log.log_exists)
        self.assertEqual((edge_brief.handoffs.available, edge_brief.handoffs.open_count), (False, None))
        self.assertEqual((edge_brief.health.broken_count, edge_brief.health.tidy_count), (None, None))

    def test_context_cli_options_sanitization_and_usage_errors(self) -> None:
        root, state = self.base / "opts", self.base / "opts-state"
        root.mkdir()
        (root / "TODO.md").write_text("## Pulse\n- Next: \x1b[31mSafe\u202eStep\x1b[0m\n", encoding="utf-8")
        code, out_txt, _ = _run_cli(
            ["--project", str(root), "--state-dir", str(state), "context", "--no-health", "--log-limit", "0", "--handoff-limit", "0"]
        )
        self.assertEqual(code, EXIT_OK)
        self.assertIn("Next: SafeStep", out_txt)
        self.assertTrue("\x1b" not in out_txt and "\u202e" not in out_txt)
        self.assertTrue("Health: skipped" in out_txt and "[handoffs:disabled]" in out_txt)

        code_bad, _, err_bad = _run_cli(
            ["--project", str(root), "--state-dir", str(state), "context", "--log-limit", "-1", "--json"]
        )
        self.assertEqual((code_bad, json.loads(err_bad)["error"]), (EXIT_USAGE, "CliUsageError"))
        for bad_timeout in (float("nan"), float("inf"), 0.0, -1.0):
            with self.assertRaises(ValueError):
                validate_context_options(ContextOptions(git_timeout_seconds=bad_timeout))
        for bad_chars in (0, 31, 501, True):
            with self.assertRaises(ValueError):
                validate_context_options(ContextOptions(max_line_chars=bad_chars))

        local_root, local_state = self.base / "lib-local", self.base / "lib-local-state"
        local_root.mkdir()
        _run_cli(["--project", str(local_root), "--state-dir", str(local_state), "setup", "apply", "--mode", "local", "--yes"])
        _run_cli(["--project", str(local_root), "--state-dir", str(local_state), "pulse", "set", "--next", "Via open"])
        opened = Project.open(local_root, state_dir=local_state)
        self.assertTrue(opened.local_mode)
        self.assertEqual(build_project_context(opened).pulse.next_step, "Via open")
        with self.assertRaises(ValueError):
            build_project_context(Project(local_root, state_dir=local_state))
        (local_root / "sk8r.toml").write_text('schema_version = 1\n[project]\nname = "both"\n', encoding="utf-8")
        with self.assertRaises(ValueError):
            build_project_context(Project(local_root, state_dir=local_state))
        self.assertNotIn("project_root", context_to_dict(build_project_context(opened))["project"])


if __name__ == "__main__":
    unittest.main()
