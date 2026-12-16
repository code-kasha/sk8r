"""Adoption preserves existing files and reverses its complete writes."""

import json
import os
import subprocess
import tomllib
from pathlib import Path
from unittest import mock, skipIf, skipUnless

from support import TempDirTestCase, git_hook_env, init_repo, run_cli

from sk8r.journal import check_writable
from sk8r.packinit import plan_adoption
from sk8r.safewrite import SafeWriteError


class AdoptionTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "project")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")

    def git(self, *args, env=None):
        return subprocess.run(["git", *args], cwd=self.root, env=env, capture_output=True, check=True).stdout

    def cli(self, *args):
        return run_cli("pack", "init", "--project", str(self.root), *args)

    def run_setup(self, *args):
        return run_cli(
            "run", "--project", str(self.root), "--t3", "off", "--no-setup", "--no-env", "--no-verify", *args
        )

    def test_claude_entry_is_opt_in(self):
        code, _, err = self.cli("--yes")
        self.assertEqual(code, 0, err)
        path = self.root / "CLAUDE.md"
        self.assertFalse(path.exists())

        code, _, err = self.cli("--yes", "--claude-md")
        self.assertEqual(code, 0, err)
        self.assertIn(b"@AGENTS.md", path.read_bytes())

    def test_pack_init_honors_configured_claude_entry(self):
        (self.root / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "demo"\n[agents]\nentry_files = ["CLAUDE.md"]\n',
            encoding="utf-8",
        )
        code, _, err = self.cli("--yes")
        self.assertEqual(code, 0, err)
        self.assertIn(b"@AGENTS.md", (self.root / "CLAUDE.md").read_bytes())

    def test_nested_task_lists(self):
        from sk8r.packinit import detect_plan

        for name in ("TODO.md", "todo.md", "plan/todo.md", "plan/TODO.md", "docs/todo.md", "docs/TODO.md"):
            with self.subTest(name=name):
                path = self.root / name
                path.parent.mkdir(exist_ok=True)
                path.write_text("- [ ] Existing task\n", encoding="utf-8")
                self.assertEqual(detect_plan(self.root), name)
                self.git("add", name)
                self.assertEqual(detect_plan(self.root), name)
                self.git("rm", "--cached", name)
                path.unlink()

    def test_dry_run_and_refusal(self):
        before = sorted(self.root.rglob("*"))
        self.assertEqual(self.cli("--dry-run", "--json", "--hook", "--remind", "claude")[0], 0)
        self.assertEqual(before, sorted(self.root.rglob("*")))
        with mock.patch("sys.stdin.isatty", return_value=False):
            self.assertEqual(self.cli()[0], 1)
        self.assertFalse((self.root / "sk8r.toml").exists())

    def assert_journal_refusal(self):
        def snapshot():
            return {path: path.read_bytes() if path.is_file() else None for path in self.root.rglob("*")}

        before = snapshot()
        self.assertEqual(self.cli("--dry-run", "--hook", "--remind", "claude")[0], 0)
        code, _, error = self.cli("--yes", "--hook", "--remind", "claude")
        self.assertEqual(code, 1)
        self.assertIn("including .git, or run the command in a terminal", error)
        self.assertEqual(snapshot(), before)

    @skipIf(os.name == "nt", "directory chmod does not deny writes on Windows")
    def test_read_only_git_refuses_adoption(self):
        git = self.root / ".git"
        mode = git.stat().st_mode
        git.chmod(0o555)
        try:
            if os.access(git, os.W_OK):
                self.skipTest("current user can write to a read-only directory")
            self.assert_journal_refusal()
        finally:
            git.chmod(mode)
        self.assertEqual(self.cli("--yes")[0], 0)

    def test_denied_journal_directory_creation_refuses_adoption(self):
        mkdir = Path.mkdir
        for blocked in (self.root / ".git/sk8r", self.root / ".git/sk8r/journal"):
            with self.subTest(blocked=blocked):

                def deny(path, *args, blocked=blocked, **kwargs):
                    if path == blocked:
                        raise PermissionError("denied")
                    return mkdir(path, *args, **kwargs)

                with mock.patch.object(Path, "mkdir", deny):
                    self.assert_journal_refusal()

    def test_writable_journal_probe_leaves_no_files_or_directories(self):
        private = self.root / ".git/sk8r"
        check_writable(self.root)
        self.assertFalse(private.exists())
        (private / "journal").mkdir(parents=True)
        history = private / "journal.json"
        history.write_bytes(b"[]")
        before = sorted(private.rglob("*"))
        check_writable(self.root)
        self.assertEqual(sorted(private.rglob("*")), before)
        self.assertEqual(history.read_bytes(), b"[]")

    def test_new_and_undo(self):
        self.assertEqual(self.cli("--yes", "--hook", "--remind", "claude")[0], 0)
        pack = (self.root / "docs/context-pack.md").read_text()
        for value in ("Rules for agents", "Next task", "Open questions", "10,000", "0/2", "Git wins"):
            self.assertIn(value, pack)
        self.assertIn("<!-- context-pack:auto:start -->\nPulse: resting", pack)
        config = tomllib.loads((self.root / "sk8r.toml").read_text(encoding="utf-8"))
        self.assertEqual(config["plan"]["pulse"], "Pulse")
        self.assertEqual(self.git("diff", "--cached"), b"")
        self.assertEqual(run_cli("undo", "--yes", "--project", str(self.root))[0], 0)
        for name in (
            "sk8r.toml",
            "TODO.md",
            "AGENTS.md",
            "docs/context-pack.md",
            ".claude/settings.json",
            ".git/hooks/pre-commit",
        ):
            self.assertFalse((self.root / name).exists(), name)

    def test_existing_plan_pulse_preview_and_undo(self):
        plan = self.root / "TODO.md"
        config = self.root / "sk8r.toml"
        original = b"# Plan\r\n\r\n## Phase 1: Build\r\n\r\n- [ ] Existing task\r\n"
        plan.write_bytes(original)
        code, out, err = self.cli("--dry-run", "--json")
        self.assertEqual((code, err), (0, ""))
        preview = json.loads(out)["plan"]
        self.assertTrue(any('[plan] pulse = "Pulse"' in step for step in preview))
        self.assertTrue(any("Add the Pulse to TODO.md" in step and "Set Next" in step for step in preview))
        self.assertEqual(plan.read_bytes(), original)
        self.assertFalse(config.exists())
        self.assertEqual(self.cli("--yes")[0], 0)
        self.assertIn(b"\r\n## Pulse\r\n", plan.read_bytes())
        self.assertIn(original.split(b"## Phase", 1)[1], plan.read_bytes())
        self.assertEqual(run_cli("undo", "--yes", "--project", str(self.root))[0], 0)
        self.assertEqual(plan.read_bytes(), original)
        self.assertFalse(config.exists())

    def test_adoption_picks_a_starter_next_that_avoids_finished_tasks(self):
        path = self.root / "TODO.md"
        path.write_text("## Phase 1: Build\n- [x] Review the plan\n", encoding="utf-8")
        code, out, err = self.cli("--yes")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Ask the project owner to choose the next task.", out)
        self.assertIn(b"Pulse: resting", (self.root / "docs/context-pack.md").read_bytes())

    def test_no_pulse_skips_new_pulse_setup_and_is_init_only(self):
        self.assertEqual(self.cli("--yes", "--no-pulse")[0], 0)
        self.assertNotIn(b"pulse", (self.root / "sk8r.toml").read_bytes())
        self.assertNotIn(b"## Pulse", (self.root / "TODO.md").read_bytes())
        self.assertNotIn(b"Pulse:", (self.root / "docs/context-pack.md").read_bytes())
        self.assertEqual(run_cli("pack", "--no-pulse", "--project", str(self.root))[0], 2)

    def test_adoption_keeps_an_existing_plan_list_and_reads_topic_claims(self):
        config = self.root / "sk8r.toml"
        config.write_text(
            'schema_version = 1\n[project]\nname = "test"\nplan = ["TODO.md", "topic.md"]\n', encoding="utf-8"
        )
        (self.root / "TODO.md").write_text("# Plan\n", encoding="utf-8")
        topic = self.root / "topic.md"
        original = "## Phase 1: Build\n- [ ] M1 Build it · `branch: phase-1-m1`\n".encode()
        topic.write_bytes(original)
        self.assertEqual(self.cli("--yes")[0], 0)
        self.assertEqual(tomllib.loads(config.read_text(encoding="utf-8"))["project"]["plan"], ["TODO.md", "topic.md"])
        self.assertEqual(topic.read_bytes(), original)
        self.assertIn(b"Pulse: beating", (self.root / "docs/context-pack.md").read_bytes())

    def test_existing_pulse_is_never_overwritten_during_adoption(self):
        plan = self.root / "TODO.md"
        handwritten = b"# Plan\n\n## Pulse\nThis is a handwritten section.\n"
        plan.write_bytes(handwritten)
        code, out, err = self.cli("--yes")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Kept the existing ## Pulse", out)
        self.assertNotIn(b"[plan]", (self.root / "sk8r.toml").read_bytes())
        self.assertEqual(plan.read_bytes(), handwritten)
        (self.root / "sk8r.toml").write_bytes((self.root / "sk8r.toml").read_bytes() + b'\n[plan]\npulse = "Pulse"\n')
        self.assertEqual(self.cli("--yes")[0], 0)
        self.assertEqual(plan.read_bytes(), handwritten)

    def test_undo_reverses_repeated_briefing_refreshes(self):
        plan = self.root / "TODO.md"
        plan.write_bytes(b"## Phase 1\n- [ ] Original task\n")
        self.git("add", "TODO.md")
        self.git("commit", "-qm", "existing plan")
        self.assertEqual(self.cli("--yes", "--no-pulse")[0], 0)
        args = ("--project", str(self.root))
        briefing = self.root / "docs/context-pack.md"
        for title in (b"First change", b"Second change"):
            plan.write_bytes(b"## Phase 1\n- [ ] " + title + b"\n")
            code, out, err = run_cli("pack", *args)
            self.assertEqual((code, err), (0, ""), out)
            self.assertIn(title, briefing.read_bytes())

        refreshed = briefing.read_bytes()
        plan.write_bytes(b"## Phase 1\n- [ ] Third change\n")
        with mock.patch("sk8r.pack.replace_file", side_effect=SafeWriteError("fixture refused replacement")):
            code, _, err = run_cli("pack", *args)
        self.assertEqual(code, 1)
        self.assertIn("fixture refused replacement", err)
        self.assertEqual(briefing.read_bytes(), refreshed)

        code, out, err = run_cli("undo", *args, "--yes")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), [".git", "TODO.md"])
        self.assertIn(b"Third change", plan.read_bytes())

    def test_undo_preserves_human_briefing_edit(self):
        self.assert_undo_keeps_edited_briefing(None)

    def test_unusable_undo_history_does_not_block_briefing_refresh(self):
        plan = self.root / "TODO.md"
        plan.write_bytes(b"## Phase 1\n- [ ] Original task\n")
        self.git("commit", "--allow-empty", "-qm", "fixture")
        self.assertEqual(self.cli("--yes")[0], 0)
        history = self.root / ".git/sk8r/journal.json"
        original_history = history.read_bytes()
        briefing = self.root / "docs/context-pack.md"
        original_briefing = briefing.read_bytes()
        plan.write_bytes(b"## Phase 1\n- [ ] Refreshed task\n")
        args = ("--project", str(self.root))
        for bad_history in (
            b"{}",
            b"[{}]",
            json.dumps([{"path": str(briefing), "command": "sk8r pack init"}]).encode(),
            b"{",
        ):
            with self.subTest(history=bad_history):
                history.write_bytes(bad_history)
                briefing.write_bytes(original_briefing)
                code, out, err = run_cli("pack", *args)
                self.assertEqual((code, err), (0, ""), out)
                self.assertIn(b"Refreshed task", briefing.read_bytes())
                self.assertEqual(history.read_bytes(), bad_history)

        refreshed = briefing.read_bytes()
        code, _, err = run_cli("undo", *args, "--yes")
        self.assertEqual(code, 1)
        self.assertTrue(err)
        self.assertEqual(briefing.read_bytes(), refreshed)

        history.write_bytes(original_history)
        briefing.write_bytes(original_briefing)
        with mock.patch("sk8r.journal.replace_file", side_effect=OSError("fixture refused journal write")):
            code, out, err = run_cli("pack", *args)
        self.assertEqual((code, err), (0, ""), out)
        refreshed = briefing.read_bytes()
        self.assertIn(b"Refreshed task", refreshed)
        self.assertEqual(history.read_bytes(), original_history)

        code, out, err = run_cli("undo", *args, "--yes")
        self.assertEqual((code, err), (1, ""))
        self.assertIn(f"Left in place: {briefing} (modified). changed since; left alone", out)
        self.assertEqual(briefing.read_bytes(), refreshed)

    def test_undo_preserves_human_briefing_edit_after_refresh(self):
        self.assert_undo_keeps_edited_briefing("before edit")

    def test_refresh_does_not_claim_human_briefing_edit(self):
        self.assert_undo_keeps_edited_briefing("after edit")

    def assert_undo_keeps_edited_briefing(self, refresh):
        plan = self.root / "TODO.md"
        plan.write_bytes(b"## Phase 1\n- [ ] Original task\n")
        self.git("commit", "--allow-empty", "-qm", "fixture")
        self.assertEqual(self.cli("--yes")[0], 0)
        args = ("--project", str(self.root))
        briefing = self.root / "docs/context-pack.md"
        note = b"\nA handwritten note to keep.\n"
        if refresh:
            plan.write_bytes(b"## Phase 1\n- [ ] A new next task\n")
        if refresh == "before edit":
            self.assertEqual(run_cli("pack", *args)[0], 0)
        briefing.write_bytes(briefing.read_bytes() + note)
        if refresh == "after edit":
            self.assertEqual(run_cli("pack", *args)[0], 0)
        edited = briefing.read_bytes()
        self.assertTrue(edited.endswith(note))
        if refresh:
            self.assertIn(b"A new next task", edited)

        code, out, err = run_cli("undo", *args, "--yes")
        self.assertEqual((code, err), (1, ""))
        self.assertIn(f"Left in place: {briefing} (modified). changed since; left alone", out)
        self.assertEqual(briefing.read_bytes(), edited)
        self.assertFalse((self.root / "sk8r.toml").exists())

    def test_adopted_unborn_branch_only_needs_its_first_commit(self):
        self.assertEqual(self.cli("--yes")[0], 0)
        args = ("--project", str(self.root))
        message = "This repository has no commits yet."
        fix = "Review and commit the generated files to make the repository's first commit."
        for command in ("status", "pack"):
            with self.subTest(command=command):
                code, _, err = run_cli(command, *args)
                self.assertEqual(code, 1)
                self.assertIn(f"{message} {fix}", err)
                self.assertNotIn("fatal:", err)
        code, out, err = run_cli("doctor", "--json", *args)
        self.assertEqual((code, err), (1, ""))
        findings = json.loads(out)["findings"]
        (finding,) = [item for item in findings if item["subject"] == "repository" and item["level"] != "ok"]
        self.assertEqual(finding["code"], "repository-no-commit")
        self.assertEqual(finding["message"], message)
        self.assertEqual(finding["fix"]["text"], fix)

        self.git("add", ".")
        self.git("commit", "-qm", "first commit")
        code, out, err = run_cli("status", "--json", *args)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["progress"], {"completed": 0, "total": 2})

    def test_work_repo_instructions_in_both_adoption_modes(self):
        for general in (False, True):
            with self.subTest(general=general):
                writes = plan_adoption(self.root, general=general).writes
                agents = next(write.new for write in writes if write.path.name == "AGENTS.md")
                self.assertIn(
                    b"In a work or client repo, check the team's rules. Until the team agrees, never stage, commit or merge "
                    b"sk8r's files or edit an existing `AGENTS.md` or `CLAUDE.md` for sk8r.",
                    agents,
                )

    def test_existing_bytes_and_idempotence(self):
        files = {
            "sk8r.toml": b'# keep\r\nschema_version = 1\r\n[project]\r\nname = "test"\r\n',
            "TODO.md": b"## Phase 1: Existing\r\n- [ ] Original\r\n",
            "AGENTS.md": b"Original bytes\xff\r\n",
            ".git/hooks/pre-commit": b"#!/bin/sh\nprintf hello\nexit 0\n",
            ".claude/settings.json": b'{"other":42,"hooks":{"PostToolUse":[{"matcher":"Other","hooks":[]}]}}',
        }
        for name, raw in files.items():
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        self.assertEqual(self.cli("--yes", "--hook", "--remind", "claude", "--no-pulse")[0], 0)
        self.assertEqual((self.root / "TODO.md").read_bytes(), files["TODO.md"])
        config = (self.root / "sk8r.toml").read_bytes()
        self.assertEqual(
            config.replace(b'pack = "docs/context-pack.md"\r\n', b"")
            .replace(b'plan = "TODO.md"\r\n', b"")
            .replace(b'records_branch = "main"\r\n', b""),
            files["sk8r.toml"],
        )
        hook = (self.root / ".git/hooks/pre-commit").read_bytes()
        self.assertLess(hook.index(b"# >>>"), hook.index(b"exit 0"))
        self.assertTrue((self.root / "AGENTS.md").read_bytes().startswith(files["AGENTS.md"]))
        self.assertEqual(self.cli("--yes", "--hook", "--remind", "claude", "--no-pulse")[0], 0)
        settings = json.loads((self.root / ".claude/settings.json").read_bytes())
        self.assertEqual(settings["other"], 42)
        self.assertEqual(len(settings["hooks"]["PostToolUse"]), 2)
        self.assertEqual(run_cli("undo", "--yes", "--project", str(self.root))[0], 0)
        for name, raw in files.items():
            self.assertEqual((self.root / name).read_bytes(), raw, name)

    def test_uncounted_tasks_warn_in_preview_briefing_refresh_and_status(self):
        plan = self.root / "TODO.md"
        original = b"## Phase 1\n- [x] Pick a name.\n\n## Next\n- [ ] Ship one thing.\n"
        plan.write_bytes(original)
        self.git("add", "TODO.md")
        self.git("commit", "-qm", "existing plan")
        code, out, err = self.cli("--dry-run", "--json", "--no-pulse")
        self.assertEqual((code, err), (0, ""))
        (note,) = [note for note in json.loads(out)["notes"] if note.startswith("Warning:")]
        self.assertIn("uncounted-tasks (TODO.md:4)", note)
        self.assertIn('add "Next" to pack.phase_prefixes', note)
        self.assertFalse((self.root / "sk8r.toml").exists())

        code, out, err = self.cli("--yes", "--no-pulse")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(note, out)
        self.assertEqual(plan.read_bytes(), original)
        pack = self.root / "docs/context-pack.md"
        warning = "`uncounted-tasks` `TODO.md:4`"
        self.assertIn(warning, pack.read_text(encoding="utf-8").split("**Warnings**", 1)[1])

        args = ("--project", str(self.root))
        plan.write_bytes(original.replace(b"## Next", b"\n## Next"))
        self.assertEqual(run_cli("pack", *args)[0], 0)
        self.assertIn(warning.replace(":4", ":5"), pack.read_text(encoding="utf-8"))
        code, out, err = run_cli("status", *args)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("uncounted-tasks L5", out)
        self.assertIn("## Next", out)

        with (self.root / "sk8r.toml").open("a", encoding="utf-8") as config:
            config.write('\n[pack]\nphase_prefixes = ["Phase ", "Next"]\n')
        self.assertEqual(run_cli("pack", *args)[0], 0)
        briefing = pack.read_text(encoding="utf-8")
        self.assertIn("1/2 tasks done", briefing)
        self.assertIn("Ship one thing.", briefing)
        self.assertNotIn("uncounted-tasks", briefing)

    def test_detection_and_configured_paths(self):
        for name in ("TODO.md", "todo.md", "custom.md"):
            with self.subTest(name=name):
                target = self.root / name
                target.write_bytes(b"## Phase 1: Keep\n- [ ] Task\n")
                config = self.root / "sk8r.toml"
                if name == "custom.md":
                    config.write_text(
                        'schema_version = 1\n[project]\nname = "x"\nplan = "custom.md"\npack = "brief.md"\n'
                    )
                adoption = plan_adoption(self.root)
                self.assertNotIn(target, [write.path for write in adoption.writes])
                if name == "custom.md":
                    self.assertTrue(adoption.notes)
                    self.assertIn(self.root / "brief.md", [write.path for write in adoption.writes])
                target.unlink()

    def test_agents_block_replaced(self):
        path = self.root / "AGENTS.md"
        path.write_bytes(b"prefix\n<!-- sk8r:start-here -->\nold\n<!-- /sk8r:start-here -->\nsuffix\xff")
        self.assertEqual(self.cli("--yes")[0], 0)
        self.assertTrue(path.read_bytes().endswith(b"\nsuffix\xff"))
        self.assertNotIn(b"\nold\n", path.read_bytes())

    def test_agents_block_says_where_to_save(self):
        path = self.root / "AGENTS.md"
        for options in (("--yes",), ("--yes", "--general")):
            with self.subTest(options):
                self.assertEqual(self.cli(*options)[0], 0)
                self.assertIn("not into a memory of your own", path.read_text(encoding="utf-8"))
                for name in ("AGENTS.md", "sk8r.toml"):
                    (self.root / name).unlink()

    def test_general_adoption_refreshes_agreement_and_defers_record_updates_to_it(self):
        (self.root / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "demo"\n[agents]\nagreement = "TEAM.md"\n',
            encoding="utf-8",
        )
        team = self.root / "TEAM.md"
        team.write_text("# Team\n\n<!-- sk8r:agents:start -->\nold\n<!-- sk8r:agents:end -->\n", encoding="utf-8")

        code, _, err = self.cli("--yes", "--general")
        self.assertEqual(code, 0, err)
        agents = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Follow the team agreement for record updates and wrap-up.", agents)
        self.assertNotIn("Record what you did", agents)
        agreement = team.read_text(encoding="utf-8")
        self.assertTrue(agreement.startswith("# Team\n"))
        self.assertIn("**Wrap up** on request in every thread", agreement)

    def test_configured_hooks_path_and_refusal(self):
        self.git("config", "core.hooksPath", "custom-hooks")
        target = self.root / "custom-hooks/pre-commit"
        target.parent.mkdir()
        target.write_bytes(b"#!/usr/bin/python\nprint(1)\n")
        code, _, err = self.cli("--yes", "--hook")
        self.assertEqual(code, 1)
        self.assertIn("Review the proposal before it writes. Nothing written.", err)
        self.assertEqual(target.read_bytes(), b"#!/usr/bin/python\nprint(1)\n")
        self.assertFalse((self.root / "sk8r.toml").exists())
        target.unlink()
        self.assertEqual(self.cli("--yes", "--hook")[0], 0)
        self.assertTrue(target.exists())
        self.assertFalse((self.root / ".git/hooks/pre-commit").exists())

    def test_branch_skip_and_changed_file_undo(self):
        (self.root / "sk8r.toml").write_text('schema_version = 1\n[project]\nname = "test"\nrecords_branch = "main"\n')
        self.git("symbolic-ref", "HEAD", "refs/heads/feature")
        self.assertEqual(self.cli("--yes")[0], 0)
        pack = self.root / "docs/context-pack.md"
        self.assertNotIn(b"Generated by", pack.read_bytes())
        pack.write_bytes(pack.read_bytes() + b"changed")
        self.assertEqual(run_cli("undo", "--yes", "--project", str(self.root))[0], 1)
        self.assertTrue(pack.read_bytes().endswith(b"changed"))

    def test_adoption_on_feature_explains_where_configuration_must_land(self):
        self.git("commit", "--allow-empty", "-qm", "initial")
        self.git("switch", "-qc", "feature/demo")
        code, out, err = self.cli("--dry-run", "--json")
        self.assertEqual((code, err), (0, ""))
        preview = json.loads(out)
        self.assertFalse(any("Refresh the pack" in step for step in preview["plan"]))
        warning = next(note for note in preview["notes"] if note.startswith("Warning:"))
        self.assertIn("You are on branch 'feature/demo'", warning)
        self.assertIn("sk8r status and sk8r pack read sk8r.toml and the plan from records branch 'main'", warning)
        self.assertIn("Commit the adoption files on 'main', or merge them into it", warning)
        self.assertFalse((self.root / "sk8r.toml").exists())

        code, out, err = self.cli("--yes")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(warning, out)
        self.assertTrue(out.splitlines()[-1].startswith("Commit the adoption files on 'main', or merge them into it"))
        self.assertNotIn(b"Generated by", (self.root / "docs/context-pack.md").read_bytes())
        self.git("add", ".")
        self.git("commit", "-qm", "adoption on feature")
        args = ("--project", str(self.root))
        for command in ("status", "pack"):
            with self.subTest(command=command):
                code, _, err = run_cli(command, *args)
                self.assertEqual(code, 1)
                self.assertIn("sk8r.toml exists in the working tree but is missing from records branch 'main'", err)
                self.assertIn("Commit sk8r.toml on 'main' or merge it there", err)
                self.assertIn("set [project] records_branch in sk8r.toml", err)
        code, out, err = run_cli("doctor", "--json", *args)
        self.assertEqual((code, err), (0, ""))
        finding = next(item for item in json.loads(out)["findings"] if item["code"] == "records-config-missing")
        self.assertEqual(finding["level"], "warn")
        self.assertIn(
            "sk8r.toml exists in the working tree but is missing from records branch 'main'", finding["message"]
        )
        self.assertIn("Commit sk8r.toml on 'main' or merge it there", finding["fix"]["text"])

        # Put the adoption commit on the records branch in this temporary repository.
        self.git("update-ref", "refs/heads/main", "HEAD")
        self.assertEqual(run_cli("status", *args)[0], 0)
        code, out, err = run_cli("doctor", "--json", *args)
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("records-config-missing", out)
        self.git("switch", "-q", "main")
        code, out, err = self.cli("--dry-run")
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("Warning: You are on", out)
        self.assertIn("Refresh the pack's generated block", out)
        self.assertEqual(run_cli("pack", *args)[0], 0)
        self.assertIn(b"Generated by", (self.root / "docs/context-pack.md").read_bytes())

    def test_custom_markers(self):
        (self.root / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "x"\n[pack]\nstart_marker = "<!-- begin -->"\nend_marker = "<!-- end -->"\n'
        )
        self.assertEqual(self.cli("--yes")[0], 0)
        self.assertIn(b"<!-- begin -->\nPulse: resting", (self.root / "docs/context-pack.md").read_bytes())

    def test_tty_confirmation(self):
        with mock.patch("sys.stdin.isatty", return_value=True), mock.patch("builtins.input", side_effect=["", "yes"]):
            self.assertEqual(self.cli()[0], 0)

    def test_real_commit_refreshes(self):
        self.assertEqual(self.cli("--yes", "--hook")[0], 0)
        env = git_hook_env(self.tmp / "hook bin")
        self.git("add", "sk8r.toml", "TODO.md", "docs/context-pack.md", "AGENTS.md")
        self.git("commit", "-qm", "initial", env=env)
        path = self.root / "TODO.md"
        path.write_bytes(path.read_bytes().replace(b"- [ ] Define", b"- [x] Define"))
        self.git("add", "TODO.md")
        self.git("commit", "-qm", "task done", env=env)
        self.assertIn(b"1/2", self.git("show", "HEAD:docs/context-pack.md"))

    def check_lowercase_commit(self):
        path = self.root / "todo.md"
        path.write_bytes(b"## Phase 1: Tasks\n- [ ] First\n- [ ] Second\n")
        self.git("add", "todo.md")
        self.git("commit", "-qm", "task list")
        result = self.cli("--yes", "--hook")
        self.assertEqual(result[0], 0, result)
        self.assertIn(b'plan = "todo.md"', (self.root / "sk8r.toml").read_bytes())
        self.assertIn(b"`todo.md`", (self.root / "AGENTS.md").read_bytes())
        env = git_hook_env(self.tmp / "hook bin")
        self.git("add", "sk8r.toml", "AGENTS.md", "docs/context-pack.md", "todo.md")
        self.git("commit", "-qm", "adopt", env=env)
        path.write_bytes(path.read_bytes().replace(b"[ ] First", b"[x] First"))
        self.git("add", "todo.md")
        self.git("commit", "-qm", "complete", env=env)
        self.assertIn(b"1/2", self.git("show", "HEAD:docs/context-pack.md"))

    @skipUnless(os.name == "nt", "requires a Windows case-insensitive filesystem")
    def test_lowercase_windows_hooked_commit(self):
        (self.root / "todo.md").write_text("test")
        if not (self.root / "TODO.md").exists():
            self.skipTest("filesystem is case-sensitive")
        self.check_lowercase_commit()

    def test_case_insensitive_exists_and_hooked_commit(self):
        original = Path.exists

        def exists(path):
            if path.parent == self.root and path.name == "TODO.md":
                return original(self.root / "todo.md")
            return original(path)

        with mock.patch.object(Path, "exists", exists):
            self.check_lowercase_commit()

    def test_untracked_spelling_and_tracked_precedence(self):
        (self.root / "todo.md").write_text("tasks")
        writes = plan_adoption(self.root).writes
        self.assertIn(b'plan = "todo.md"', next(w.new for w in writes if w.path.name == "sk8r.toml"))
        self.git("add", "todo.md")
        with mock.patch.object(Path, "iterdir", return_value=iter([self.root / "TODO.md"])):
            writes = plan_adoption(self.root).writes
        self.assertIn(b'plan = "todo.md"', next(w.new for w in writes if w.path.name == "sk8r.toml"))

    def test_plan_wording_new_and_existing(self):
        result = self.cli("--dry-run", "--json", "--hook", "--remind", "claude")
        steps = json.loads(result[1])["plan"]
        for phrase in (
            'Set plan = "TODO.md", pack = "docs/context-pack.md" and records_branch = "main" in sk8r.toml (create it)',
            "Create TODO.md with starter tasks",
            "Create docs/context-pack.md from the template",
            "Create AGENTS.md with the start-here block",
            "Create the pre-commit hook (.git/hooks/pre-commit) with the sk8r stanza",
            "Create .claude/settings.json with the commit reminder",
        ):
            self.assertTrue(any(step.startswith(phrase) for step in steps), steps)
        self.assertNotIn(str(self.root), result[1])
        (self.root / "AGENTS.md").write_text("existing")
        (self.root / "sk8r.toml").write_text('schema_version = 1\n[project]\nname = "test"\n')
        (self.root / ".git/hooks/pre-commit").write_bytes(b"#!/bin/sh\nexit 0\n")
        settings = self.root / ".claude/settings.json"
        settings.parent.mkdir()
        settings.write_text('{"other":42}')
        result = self.cli("--dry-run", "--hook", "--remind", "claude")
        for phrase in (
            "keep other settings",
            "Append the start-here block to AGENTS.md",
            "Insert the sk8r stanza into the existing pre-commit hook (.git/hooks/pre-commit), before its final exit",
            "Merge the commit reminder into .claude/settings.json (other settings kept)",
            "Refresh the pack's generated block",
        ):
            self.assertIn(phrase, result[1])
        self.assertEqual(self.cli("--yes", "--hook")[0], 0)
        agents = self.root / "AGENTS.md"
        agents.write_bytes(agents.read_bytes().replace(b"Git wins", b"Old wins"))
        hook = self.root / ".git/hooks/pre-commit"
        hook.write_bytes(hook.read_bytes().replace(b"# >>> sk8r pack hook\n", b"# >>> sk8r pack hook\n# stale\n"))
        result = self.cli("--dry-run", "--hook")
        self.assertIn("Replace the start-here block in AGENTS.md", result[1])
        self.assertIn("Replace the sk8r block in the pre-commit hook", result[1])

    def test_run_pack_and_default(self):
        (self.root / "index.html").write_text("hello")
        for flags in (("--pack",), ()):
            with self.subTest(flags=flags):
                defaults = self.tmp / "defaults.toml"
                defaults.write_text("schema_version = 1\n[pack]\nadopt = true\n")
                result = run_cli(
                    "--defaults",
                    str(defaults),
                    "run",
                    "--project",
                    str(self.root),
                    "--preset",
                    "python-server",
                    "--t3",
                    "off",
                    "--dry-run",
                    "--json",
                    *flags,
                )
                self.assertEqual(result[0], 0, result)
                self.assertIn("context pack", result[1])
                master_hint = "--master" if flags else "--pack --master"
                self.assertIn(f"No master model chosen; set one with {master_hint} NAME", result[2])

    def test_run_off_records_branch_previews_deferred_refresh_with_flag_or_defaults(self):
        self.git("commit", "--allow-empty", "-qm", "initial")
        self.git("branch", "records")
        self.git("switch", "-qc", "feature/demo")
        config = self.root / "sk8r.toml"
        config.write_text(
            'schema_version = 1\n[project]\nname = "test"\nrecords_branch = "records"\n', encoding="utf-8"
        )
        defaults = self.tmp / "defaults.toml"
        defaults.write_text("schema_version = 1\n[pack]\nadopt = true\n", encoding="utf-8")
        for global_flags, pack_flags in (((), ("--pack",)), (("--defaults", str(defaults)), ())):
            with self.subTest(pack_flags=pack_flags):
                code, out, err = run_cli(
                    *global_flags,
                    "run",
                    "--project",
                    str(self.root),
                    "--preset",
                    "python-server",
                    "--t3",
                    "off",
                    "--json",
                    "--dry-run",
                    *pack_flags,
                )
                self.assertEqual(code, 0, err)
                self.assertIn("read sk8r.toml and the plan from records branch 'records'", err)
                self.assertIn("Commit the adoption files on 'records', or merge them into it", err)
                steps = [step for step in json.loads(out)["plan"] if step["action"] == "context pack"]
                self.assertTrue(steps)
                self.assertFalse(any("refresh" in step["path"] for step in steps))
        self.assertFalse((self.root / "docs/context-pack.md").exists())

    def test_run_pack_previews_and_records_models(self):
        self.git("commit", "--allow-empty", "-qm", "initial")
        flags = ("--preset", "python-server", "--pack", "--master=demo", "--model", "helper", "--model", "qwen3:8b")
        config_path = self.root / "sk8r.toml"
        code, out, err = self.run_setup("--dry-run", "--json", *flags)
        self.assertEqual(code, 0, err)
        config_step = next(
            step
            for step in json.loads(out)["plan"]
            if step["action"] == "context pack" and step["path"] == str(config_path)
        )
        self.assertIn("record master demo (demo) and other models helper, qwen3:8b", config_step["description"])
        self.assertFalse(config_path.exists())

        code, out, err = self.run_setup("--yes", *flags)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(config_step["description"], out)
        config = tomllib.loads(config_path.read_text(encoding="utf-8"))
        self.assertEqual(config["agents"]["lead"], "demo")
        self.assertEqual({entry["model"] for entry in config["teammates"].values()}, {"demo", "helper", "qwen3:8b"})
        code, out, err = run_cli("team", "--project", str(self.root), "--json")
        self.assertEqual((code, err), (0, ""))
        team = json.loads(out)
        self.assertEqual(team["lead"], "demo")
        self.assertEqual({mate["identifier"] for mate in team["teammates"]}, {"demo", "helper", "qwen3:8b"})

    def test_run_reports_profile_configuration_before_and_after_writing_it(self):
        self.assertEqual(self.cli("--yes")[0], 0)
        self.git("add", ".")
        self.git("commit", "-qm", "briefing only")
        config = self.root / "sk8r.toml"
        before = config.read_bytes()
        preset = ("--preset", "python-server", "--set", "port=18009")
        for flags, value, reason in (
            ((*preset, "--dry-run"), False, "would create"),
            ((*preset, "--yes"), True, "configuration written"),
            (("--dry-run",), True, "configuration exists"),
        ):
            with self.subTest(reason=reason):
                code, out, err = self.run_setup("--json", *flags)
                self.assertEqual(code, 0, err)
                state = json.loads(out)["states"]["serve"]["configured"]
                self.assertEqual(state, {"value": value, "reason": reason})
                if not value:
                    self.assertEqual(config.read_bytes(), before)

    def test_run_pack_carries_models_through_interactive_approval(self):
        self.git("commit", "--allow-empty", "-qm", "initial")
        flags = ("--preset", "python-server", "--pack", "--master", "demo", "--model", "helper")
        config_path = self.root / "sk8r.toml"
        for answer in ("no", "yes"):
            with (
                self.subTest(answer=answer),
                mock.patch("sys.stdin.isatty", return_value=True),
                mock.patch("builtins.input", return_value=answer) as confirm,
            ):
                code, out, _ = self.run_setup(*flags)
                self.assertEqual(code, 0 if answer == "yes" else 1, out)
                self.assertIn("record master demo (demo) and other models helper", out)
                confirm.assert_called_once_with()
                self.assertEqual(config_path.exists(), answer == "yes")
        self.assertEqual(tomllib.loads(config_path.read_text(encoding="utf-8"))["agents"]["lead"], "demo")

    def test_run_pack_model_usage_and_validation(self):
        defaults = self.tmp / "defaults.toml"
        defaults.write_text("schema_version = 1\n[pack]\nadopt = true\n", encoding="utf-8")
        for flag in ("--master", "--model"):
            with self.subTest(flag=flag):
                code, _, err = run_cli("--defaults", str(defaults), "run", flag, "demo")
                self.assertEqual(code, 2)
                self.assertIn("require sk8r run --pack", err)

        for flags, error in (
            (("--master", "demo", "--master", "second"), "pass --master once"),
            (("--master", "bad|name"), "not a usable model name"),
            (("--model", "helper"), "choose the one master with --master"),
        ):
            with self.subTest(flags=flags):
                code, _, err = self.run_setup("--preset", "python-server", "--pack", "--dry-run", *flags)
                self.assertEqual(code, 1)
                self.assertIn(error, err)
        self.assertFalse((self.root / "sk8r.toml").exists())

    def test_run_pack_master_hint_names_an_accepted_flag(self):
        self.git("commit", "--allow-empty", "-qm", "initial")
        flags = ("--preset", "python-server", "--pack", "--dry-run")
        code, out, err = self.run_setup(*flags)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("No master model chosen; set one with --master NAME", out)
        code, out, err = self.run_setup(*flags, "--master", "demo")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("record master demo (demo)", out)
        self.assertNotIn("No master model chosen", out)

    def test_external_hooks_and_undo(self):
        folder = self.tmp / "external-hooks"
        folder.mkdir()
        target = folder / "pre-commit"
        prior = b"#!/bin/sh\necho existing\nexit 0\n"
        target.write_bytes(prior)
        self.git("config", "core.hooksPath", str(folder))
        self.assertEqual(self.cli("--yes", "--hook")[0], 0)
        self.assertEqual(run_cli("undo", "--yes", "--project", str(self.root))[0], 0)
        self.assertEqual(target.read_bytes(), prior)

    def test_existing_pack_handwriting_preserved(self):
        path = self.root / "brief.md"
        prior = b"before\xff\n<!-- context-pack:auto:start -->\nstale\n<!-- context-pack:auto:end -->\nafter\xff"
        path.write_bytes(prior)
        self.assertEqual(self.cli("--yes", "--pack", "brief.md")[0], 0)
        self.assertTrue(path.read_bytes().startswith(b"before\xff\n"))
        self.assertTrue(path.read_bytes().endswith(b"after\xff"))
        self.assertEqual(run_cli("undo", "--yes", "--project", str(self.root))[0], 0)
        self.assertEqual(path.read_bytes(), prior)

    def test_run_pack_actual_and_undo(self):
        (self.root / "index.html").write_text("hello")
        self.git("add", "index.html")
        self.git("commit", "-qm", "initial")
        result = run_cli(
            "run",
            "--project",
            str(self.root),
            "--preset",
            "python-server",
            "--pack",
            "--yes",
            "--no-setup",
            "--no-env",
            "--no-verify",
            "--t3",
            "off",
        )
        self.assertEqual(result[0], 0, result)
        self.assertTrue((self.root / "docs/context-pack.md").exists())
        self.assertEqual(run_cli("undo", "--yes", "--project", str(self.root))[0], 0)
        self.assertFalse((self.root / "sk8r.toml").exists())

    def test_new_list_replaces_incompatible_prefixes(self):
        (self.root / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "x"\n[pack]\nphase_prefixes = ["Milestone "] # keep\nnext_tasks = 2\n'
        )
        result = self.cli("--yes")
        self.assertEqual(result[0], 0, result)
        self.assertIn(b"0/2", (self.root / "docs/context-pack.md").read_bytes())
        self.assertIn(b"# keep", (self.root / "sk8r.toml").read_bytes())

    def test_hook_manager_refused(self):
        target = self.root / ".git/hooks/pre-commit"
        target.write_bytes(b"#!/bin/sh\n# generated by pre_commit\nexit 0\n")
        self.assertEqual(self.cli("--hook", "--yes")[0], 1)
        self.assertFalse((self.root / "sk8r.toml").exists())

    def test_master_hooked_commit(self):
        self.git("symbolic-ref", "HEAD", "refs/heads/master")
        self.check_lowercase_commit()
        self.assertIn(b'records_branch = "master"', (self.root / "sk8r.toml").read_bytes())

    def test_detached_without_main_or_master_refused(self):
        self.git("symbolic-ref", "HEAD", "refs/heads/trunk")  # neither main nor master to infer
        (self.root / "todo.md").write_text("tasks")
        self.git("add", "todo.md")
        self.git("commit", "-qm", "initial")
        self.git("checkout", "--detach")
        with self.assertRaisesRegex(ValueError, "detached HEAD"):
            plan_adoption(self.root)
        self.assertFalse((self.root / "sk8r.toml").exists())

    def test_external_label_and_other_drive(self):
        folder = self.tmp / "hooks"
        self.git("config", "core.hooksPath", str(folder))
        for patched in (False, True):
            with self.subTest(other_drive=patched):
                with (
                    mock.patch("sk8r.packinit.os.path.relpath", side_effect=ValueError)
                    if patched
                    else mock.patch("sk8r.packinit.os.path.relpath", wraps=os.path.relpath)
                ):
                    writes = plan_adoption(self.root, hook=True).writes
                hook = next(w for w in writes if w.path.name == "pre-commit")
                self.assertIn((folder / "pre-commit").as_posix(), hook.description)

    def test_partial_undo_reports_what_happened(self):
        self.assertEqual(self.cli("--general", "--yes", "--master", "lead")[0], 0)
        plan = self.root / "TODO.md"
        edited = plan.read_bytes() + b"\nThe owner's later booking notes.\n"
        plan.write_bytes(edited)
        args = ("undo", "--project", str(self.root))

        code, preview, err = run_cli(*args, "--dry-run")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"Undo created: {plan}", preview)
        self.assertTrue((self.root / "AGENTS.md").is_file())
        self.assertEqual(plan.read_bytes(), edited)

        code, out, err = run_cli(*args, "--yes")
        self.assertEqual((code, err), (1, ""))
        for name in ("AGENTS.md", "log.md"):
            path = self.root / name
            self.assertIn(f"Reversed created: {path}", out)
            self.assertFalse(path.exists())
        self.assertIn(f"Left in place: {plan}", out)
        self.assertIn("changed since", out)
        self.assertIn("It left 1 in place.", out)
        self.assertEqual(plan.read_bytes(), edited)
