"""Step 4.3: `sk8r step new` in temporary repositories."""

import json
import subprocess
from unittest.mock import patch

from support import TempDirTestCase, init_repo, run_cli, write_config

CONFIG = """schema_version = 1
[project]
name = "p"

[agents]
lead = "claude-opus-5-5"

[teammates.claude-opus-5-5]
display_name = "Claude Opus 5.5"
maker = "Anthropic"

[teammates.gpt-6-1-sol]
display_name = "GPT-6.1 Sol"
model = "gpt-6.1-sol"
maker = "OpenAI"

[teammates.astra]
display_name = "GPT-6 Astra"
maker = "OpenAI"
active = false
"""
PLAN = (
    "## Phase 1\n"
    "- [ ] build it · `assigned_to: gpt-6.1-sol` · `branch: phase-1-build`\n"
    "- [ ] other work · `assigned_to: claude-opus-5-5` · `branch: phase-1-other`\n"
    "- [x] done · `assigned_to: gpt-6.1-sol`\n"
)


class StepNewTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        write_config(self.root, CONFIG)
        self.write_plan(PLAN)
        self.commit("records")
        self.git("branch", "phase-1")
        no_tty = patch("sys.stdin.isatty", return_value=False)
        no_tty.start()
        self.addCleanup(no_tty.stop)

    def git(self, *args):
        return subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def write_plan(self, text):
        (self.root / "TODO.md").write_text(text, encoding="utf-8")

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-qm", message)

    def step(self, *args):
        return run_cli("step", "new", *args, "--project", str(self.root))

    def head(self):
        return self.git("rev-parse", "--abbrev-ref", "HEAD")

    def branches(self):
        return set(self.git("for-each-ref", "--format=%(refname:short)", "refs/heads").split())

    def refused(self, code, *args):
        before = (self.head(), self.branches())
        status, out, err = self.step(*args)
        self.assertEqual(status, 1, out + err)
        self.assertIn(f"refused [{code}]", err)
        self.assertIn("Nothing changed.", err)
        self.assertEqual((self.head(), self.branches()), before)
        return err

    def test_dry_run_changes_nothing(self):
        before = self.branches()
        code, out, err = self.step("phase-1-build", "--from", "phase-1", "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertIn("Task: TODO.md:2 build it", out)
        self.assertIn("Assignee: GPT-6.1 Sol (gpt-6.1-sol)", out)
        self.assertIn("Claim read from: main@", out)
        self.assertIn("1. git switch -c phase-1-build phase-1", out)
        self.assertIn("TODO.md:3 other work | claude-opus-5-5 | phase-1-other", out)
        self.assertIn("Dry run: nothing changed.", out)
        self.assertEqual(self.head(), "main")
        self.assertEqual(self.branches(), before)

    def test_yes_creates_and_switches(self):
        base = self.git("rev-parse", "phase-1")
        code, out, err = self.step("phase-1-build", "--from", "phase-1", "--yes")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.head(), "phase-1-build")
        self.assertEqual(self.git("rev-parse", "HEAD"), base)
        self.assertIn("To go back: git switch main; git branch -d phase-1-build", out)

    def test_confirmation_required_without_a_terminal(self):
        code, _, err = self.step("phase-1-build", "--from", "phase-1")
        self.assertEqual(code, 1)
        self.assertIn("confirmation required", err)
        self.assertNotIn("phase-1-build", self.branches())

    def test_interactive_yes(self):
        with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value="y"):
            code, _, err = self.step("phase-1-build", "--from", "phase-1")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.head(), "phase-1-build")

    def test_missing_base_needs_create_base(self):
        err = self.refused("base-missing", "phase-1-build", "--from", "phase-2")
        self.assertIn("Did you mean phase-1?", err)
        self.assertIn("--create-base", err)
        main = self.git("rev-parse", "main")
        code, out, err = self.step("phase-1-build", "--from", "phase-2", "--create-base", "--yes")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.git("rev-parse", "phase-2"), main)
        self.assertEqual(self.head(), "phase-1-build")
        self.assertIn("git branch -d phase-2", out)

    def test_create_base_dry_run_lists_both_commands(self):
        code, out, _ = self.step("phase-1-build", "--from", "phase-2", "--create-base", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("1. git branch phase-2 ", out)
        self.assertIn("2. git switch -c phase-1-build phase-2", out)
        self.assertNotIn("phase-2", self.branches())

    def test_uncommitted_changes_refuse(self):
        self.write_plan(PLAN + "- [ ] more\n")
        err = self.refused("uncommitted-changes", "phase-1-build", "--from", "phase-1")
        self.assertIn("1 unstaged", err)
        self.git("add", "TODO.md")
        self.refused("uncommitted-changes", "phase-1-build", "--from", "phase-1")

    def test_untracked_files_are_allowed(self):
        (self.root / "scratch.txt").write_text("x", encoding="utf-8")
        code, out, _ = self.step("phase-1-build", "--from", "phase-1", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("1 untracked file(s) stay in the folder", out)

    def test_only_a_claim_on_the_records_branch_counts(self):
        self.refused("no-claim", "phase-1-new", "--from", "phase-1")
        # A claim committed on another branch is not recorded.
        self.git("switch", "-q", "phase-1")
        self.write_plan(PLAN + "- [ ] new · `assigned_to: gpt-6.1-sol` · `branch: phase-1-new`\n")
        self.commit("claim off main")
        self.refused("no-claim", "phase-1-new", "--from", "phase-1")

    def test_continuation_claims_warn_without_changing_the_policy(self):
        self.write_plan(
            "## Phase 1\n- [ ] build it\n  · `assigned_to: gpt-6.1-sol` · `branch: phase-1-build`\n"
            "- [ ] other · `branch: phase-1-other`\n  · `assigned_to: claude-opus-5-5`\n"
        )
        self.commit("misplaced claim fields")
        for branch in ("phase-1-build", "phase-1-other"):
            self.git("branch", branch)

        args = ("--project", str(self.root), "--json")
        code, out, err = run_cli("status", *args)
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual([lock["branch"] for lock in data["locks"]], ["phase-1-other"])
        self.assertEqual([w["line"] for w in data["warnings"] if w["code"] == "claim-on-continuation"], [3, 3, 5])

        for action in ("new", "check"):
            code, out, _ = run_cli("step", action, "phase-1-build", "--from", "phase-1", *args)
            self.assertEqual(code, 1)
            refusal = json.loads(out)["refused"]
            self.assertEqual(refusal["code"], "no-claim")
            self.assertIn("TODO.md:3", refusal["fix"])
            self.assertIn("first line (L2)", refusal["fix"])
            self.assertNotIn("TODO.md:5", refusal["fix"])

        err = self.refused("claim-unassigned", "phase-1-other", "--from", "phase-1")
        self.assertIn("first line (L4)", err)
        code, out, err = run_cli("step", "check", "phase-1-other", "--from", "phase-1", *args)
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertIsNone(data["assignee"])
        self.assertTrue(any("first line (L4)" in item["message"] for item in data["info"]))

    def test_claim_problems(self):
        self.write_plan(
            PLAN
            + "- [ ] loose · `branch: phase-1-loose`\n"
            + "- [ ] a · `assigned_to: gpt-6.1-sol` · `branch: phase-1-two`\n"
            + "- [ ] b · `assigned_to: claude-opus-5-5` · `branch: phase-1-two`\n"
            + "- [ ] c · `assigned_to: someone` · `branch: phase-1-who`\n"
            + "- [ ] d · `assigned_to: astra` · `branch: phase-1-old`\n"
            + "- [x] e · `assigned_to: gpt-6.1-sol` · `branch: phase-1-closed`\n"
        )
        self.commit("claims")
        self.refused("claim-unassigned", "phase-1-loose", "--from", "phase-1")
        self.assertIn(
            "claude-opus-5-5, gpt-6.1-sol", self.refused("claim-conflict", "phase-1-two", "--from", "phase-1")
        )
        self.refused("assignee-unknown", "phase-1-who", "--from", "phase-1")
        self.refused("assignee-inactive", "phase-1-old", "--from", "phase-1")
        self.refused("no-claim", "phase-1-closed", "--from", "phase-1")

    def test_shared_branch_with_one_assignee(self):
        self.write_plan(PLAN + "- [ ] part two · `assigned_to: gpt-6.1-sol` · `branch: phase-1-build`\n")
        self.commit("shared")
        code, out, _ = self.step("phase-1-build", "--from", "phase-1", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("Task: TODO.md:2 build it", out)
        self.assertIn("Task: TODO.md:5 part two", out)

    def test_without_teammates_any_assignee_counts(self):
        write_config(self.root, 'schema_version = 1\n[project]\nname = "p"\n')
        self.commit("no team")
        code, out, _ = self.step("phase-1-build", "--from", "phase-1", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("Assignee: gpt-6.1-sol", out)

    def test_existing_branch_refuses(self):
        self.git("branch", "phase-1-build")
        self.assertIn("git switch phase-1-build", self.refused("branch-exists", "phase-1-build", "--from", "phase-1"))

    def test_operation_in_progress_refuses(self):
        gitdir = self.root / ".git"
        (gitdir / "MERGE_HEAD").write_text(self.git("rev-parse", "HEAD") + "\n", encoding="utf-8")
        self.assertIn(
            "a merge is in progress", self.refused("operation-in-progress", "phase-1-build", "--from", "phase-1")
        )

    def test_names(self):
        self.refused("invalid-name", "bad..name", "--from", "phase-1")
        self.refused("invalid-name", "phase-1-build", "--from=-x")
        self.refused("same-branch", "phase-1", "--from", "phase-1")

    def test_base_behind_records(self):
        (self.root / "notes.md").write_text("x", encoding="utf-8")
        self.commit("record update")
        code, out, _ = self.step("phase-1-build", "--from", "phase-1", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("phase-1 is 1 commit(s) behind main; after switching, `git merge main`", out)

    def test_works_from_another_branch(self):
        self.git("switch", "-q", "phase-1")
        code, out, err = self.step("phase-1-build", "--from", "phase-1", "--yes")
        self.assertEqual(code, 0, err)
        self.assertIn("To go back: git switch phase-1;", out)

    def test_json(self):
        code, out, _ = self.step("phase-1-build", "--from", "phase-1", "--dry-run", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual((data["step_version"], data["action"], data["ok"], data["done"]), (1, "new", True, False))
        self.assertEqual(data["plan"]["assignee"], "gpt-6.1-sol")
        self.assertEqual(data["plan"]["commands"], [["git", "switch", "-c", "phase-1-build", "phase-1"]])
        code, out, _ = self.step("phase-1-build", "--from", "phase-1", "--yes", "--json")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["done"])
        code, out, _ = self.step("phase-1-other", "--from", "nowhere", "--json")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["refused"]["code"], "base-missing")

    def test_usage(self):
        code, _, _ = run_cli("step", "new", "phase-1-build")
        self.assertEqual(code, 2)
        code, _, _ = run_cli("step")
        self.assertEqual(code, 2)
