"""Adoption preserves existing files and reverses its complete writes."""

import json
import os
import subprocess
from pathlib import Path
from unittest import mock, skipIf, skipUnless

from support import TempDirTestCase, git_hook_env, init_repo, run_cli

from sk8r.journal import check_writable
from sk8r.packinit import plan_adoption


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

    def test_work_repo_instructions_in_both_adoption_modes(self):
        for general in (False, True):
            with self.subTest(general=general):
                writes, _ = plan_adoption(self.root, general=general)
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
        self.assertEqual(self.cli("--yes", "--hook", "--remind", "claude")[0], 0)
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
        self.assertEqual(self.cli("--yes", "--hook", "--remind", "claude")[0], 0)
        settings = json.loads((self.root / ".claude/settings.json").read_bytes())
        self.assertEqual(settings["other"], 42)
        self.assertEqual(len(settings["hooks"]["PostToolUse"]), 2)
        self.assertEqual(run_cli("undo", "--yes", "--project", str(self.root))[0], 0)
        for name, raw in files.items():
            self.assertEqual((self.root / name).read_bytes(), raw, name)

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
                writes, notes = plan_adoption(self.root)
                self.assertNotIn(target, [write.path for write in writes])
                if name == "custom.md":
                    self.assertTrue(notes)
                    self.assertIn(self.root / "brief.md", [write.path for write in writes])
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

    def test_custom_markers(self):
        (self.root / "sk8r.toml").write_text(
            'schema_version = 1\n[project]\nname = "x"\n[pack]\nstart_marker = "<!-- begin -->"\nend_marker = "<!-- end -->"\n'
        )
        self.assertEqual(self.cli("--yes")[0], 0)
        self.assertIn(b"<!-- begin -->\nGenerated by", (self.root / "docs/context-pack.md").read_bytes())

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
        self.git("add", "sk8r.toml", "AGENTS.md", "docs/context-pack.md")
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
        writes, _ = plan_adoption(self.root)
        self.assertIn(b'plan = "todo.md"', next(w.new for w in writes if w.path.name == "sk8r.toml"))
        self.git("add", "todo.md")
        with mock.patch.object(Path, "iterdir", return_value=iter([self.root / "TODO.md"])):
            writes, _ = plan_adoption(self.root)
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
            self.assertIn(phrase, steps)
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
                    writes, _ = plan_adoption(self.root, hook=True)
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
