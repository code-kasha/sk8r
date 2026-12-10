"""Step 4.4: `sk8r brief` and `sk8r step check` in temporary repositories."""

import json
import subprocess
from pathlib import Path

from support import TempDirTestCase, init_repo, run_cli, write_config

CONFIG = """schema_version = 1
[project]
name = "demo"

[agents]
lead = "claude-opus-5-5"
records = ["README.md"]
never_create = [".env", "**/*.pem"]
checks = ["uv run ruff check", "uv run python -m unittest"]

[teammates.claude-opus-5-5]
display_name = "Claude Opus 5.5"
maker = "Anthropic"
email = "noreply@anthropic.com"

[teammates.gpt-6-1-sol]
display_name = "GPT-6.1 Sol"
model = "gpt-6.1-sol"
maker = "OpenAI"
email = "noreply@openai.com"
may_create = ["src/**", "tests/**"]

[teammates.terra]
display_name = "GPT-6.1 Terra"
model = "gpt-6.1-terra"
maker = "OpenAI"
"""
PLAN = (
    "# Plan\n\n"
    "## Phase 1: build (S)\n\n"
    "- [ ] **1.1 Build it (S)** · `assigned_to: gpt-6.1-sol` · `branch: phase-1-build` · `may_create: e2e/**`\n"
    "  The first slice, with its tests.\n"
    "  No screens yet.\n"
    "- [ ] **1.2 Lead work (S)** · `assigned_to: claude-opus-5-5` · `branch: phase-1-lead`\n"
    "- [ ] **1.3 Unclaimed (S)** · `assigned_to: gpt-6.1-terra`\n"
)
SOL = "Co-Authored-By: GPT-6.1 Sol (gpt-6.1-sol) <noreply@openai.com>"


class RepoCase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        write_config(self.root, CONFIG)
        self.write("TODO.md", PLAN)
        self.write("README.md", "demo\n")
        self.commit("records")
        self.git("branch", "phase-1")

    def git(self, *args):
        return subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, message, *trailer):
        self.git("add", "-A")
        self.git("commit", "-qm", "\n\n".join((message, *trailer)))


class TaskNotesTests(TempDirTestCase):
    def test_notes_stop_at_blank_unindented_or_task_lines(self):
        import tomllib

        from sk8r.config import parse_config
        from sk8r.plan import parse_plan

        config = parse_config(tomllib.loads('schema_version = 1\n[project]\nname = "p"\n'), source=Path("x"))
        plan = parse_plan(
            "## Phase 1\n"
            "- [ ] a\n"
            "  note one\n"
            "\tnote two\n"
            "  - [ ] nested\n"
            "    nested note\n"
            "\n"
            "  not a note after a blank\n"
            "- [ ] b\n"
            "plain text\n"
            "  not b's either\n",
            config,
        )
        a, nested, b = plan.tasks
        self.assertEqual(a.notes, ("note one", "note two"))
        self.assertEqual(nested.notes, ("nested note",))
        self.assertEqual(b.notes, ())


class BriefTests(RepoCase):
    def brief(self, *args):
        return run_cli("brief", *args, "--project", str(self.root))

    def test_full_brief_from_the_records(self):
        code, out, err = self.brief("phase-1-build", "--from", "phase-1")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")  # every fact found: no warnings
        self.assertIn('You\'re GPT-6.1 Sol (gpt-6.1-sol) on demo, task "1.1 Build it (S)" (TODO.md:5),', out)
        self.assertIn("Phase 1: build (S), lead Claude Opus 5.5 (claude-opus-5-5).", out)
        self.assertIn("Read first: AGENTS.md, docs/context-pack.md, and the task in TODO.md", out)
        self.assertIn("Branch: phase-1-build, from phase-1.", out)
        self.assertIn("Scope: 1.1 Build it (S) The first slice, with its tests. No screens yet.", out)
        self.assertIn("May create files in: src/**, tests/**, e2e/**.", out)
        self.assertIn("Never create: .env, **/*.pem.", out)
        self.assertIn("README.md, sk8r.toml [agents] and [teammates]", out)
        self.assertIn("Checks before every commit: uv run ruff check; uv run python -m unittest.", out)
        self.assertIn("[HANDOFF] phase-1-build@<sha>", out)
        self.assertIn(f"Commit trailer: {SOL}", out)

    def test_task_references(self):
        for ref in ("5", "TODO.md:5", "./TODO.md:5"):
            code, out, err = self.brief(ref, "--from", "phase-1")
            self.assertEqual(code, 0, err)
            self.assertIn("1.1 Build it", out)
        for ref, message in (
            ("PLAN.md:5", "PLAN.md is not the plan; the plan is TODO.md"),
            ("6", "no task at TODO.md:6"),
            ("nowhere", "no task in TODO.md has the code 'nowhere' or claims branch 'nowhere'"),
        ):
            code, _, err = self.brief(ref)
            self.assertEqual(code, 1)
            self.assertIn(message, err)

    def test_task_codes(self):
        # P9: a bare number or code finds the task that starts with it (log 532).
        self.write(
            "TODO.md",
            PLAN
            + "\n## Phase 2: more (S)\n\n"
            + "- [x] **P4 Old (S)** · `assigned_to: gpt-6.1-sol`\n"
            + "- [ ] **P4 New (S)** · `assigned_to: gpt-6.1-sol`\n"
            + "- [ ] **40 Docs (S)** · `assigned_to: gpt-6.1-sol`\n"
            + "- [ ] **M1 One (S)** · `assigned_to: gpt-6.1-sol`\n"
            + "- [ ] **M1 Two (S)** · `assigned_to: gpt-6.1-sol`\n",
        )
        self.commit("codes")
        # With one plan file, a number that is a task's line keeps meaning that line (14 is "P4 New").
        for ref, title in (
            ("P4", "P4 New"),
            ("p4", "P4 New"),
            ("40", "40 Docs"),
            ("5", "1.1 Build it"),
            ("14", "P4 New"),
        ):
            code, out, err = self.brief(ref, "--from", "phase-1")
            self.assertEqual(code, 0, (ref, err))
            self.assertIn(title, out)
        code, _, err = self.brief("M1")
        self.assertEqual(code, 1)
        self.assertIn("several tasks have the code M1: TODO.md:16, TODO.md:17; name one as <file>:<line>", err)
        code, _, err = self.brief("Q9")
        self.assertEqual(code, 1)
        self.assertIn("no task in TODO.md has the code 'Q9' or claims branch 'Q9'", err)

    def test_lead_brief(self):
        code, out, _ = self.brief("phase-1-lead", "--from", "phase-1")
        self.assertEqual(code, 0)
        self.assertIn("May create files in: anything except never_create (you lead).", out)

    def test_missing_facts_are_marked_not_invented(self):
        code, out, err = self.brief("9")
        self.assertEqual(code, 0)
        self.assertIn("Branch: <to fill: branch>, from <to fill: base>.", out)
        self.assertIn("Commit trailer: Co-Authored-By: GPT-6.1 Terra (gpt-6.1-terra) <to fill: email>", out)
        for code_name in ("no-claim", "no-base", "no-email"):
            self.assertIn(f"warning [{code_name}]", err)

    def test_without_agents(self):
        write_config(self.root, 'schema_version = 1\n[project]\nname = "demo"\n')
        self.commit("no team")
        code, out, err = self.brief("phase-1-build", "--from", "phase-1")
        self.assertEqual(code, 0)
        self.assertIn("May create files in: <to fill: may_create>.", out)
        self.assertIn("lead <to fill: lead>", out)
        for code_name in ("no-agents", "no-checks", "no-lead", "unknown-teammate"):
            self.assertIn(f"warning [{code_name}]", err)

    def test_reads_the_committed_registry(self):
        # R1: an uncommitted edit on the records branch does not change the brief.
        config = self.root / "sk8r.toml"
        config.write_text(config.read_text(encoding="utf-8").replace('"src/**", "tests/**"', '"**"'), encoding="utf-8")
        _, out, _ = self.brief("phase-1-build", "--from", "phase-1")
        self.assertIn("May create files in: src/**, tests/**, e2e/**.", out)

    def test_json(self):
        code, out, _ = self.brief("phase-1-build", "--from", "phase-1", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["brief_version"], 1)
        self.assertEqual(data["task"]["notes"], ["The first slice, with its tests.", "No screens yet."])
        self.assertEqual(data["facts"]["branch"], "phase-1-build")
        self.assertEqual(data["warnings"], [])
        self.assertTrue(data["text"].startswith("You're GPT-6.1 Sol"))


class StepCheckTests(RepoCase):
    def setUp(self):
        super().setUp()
        self.git("switch", "-qc", "phase-1-build", "phase-1")

    def check(self, branch="phase-1-build", base="phase-1", *extra):
        code, out, err = run_cli("step", "check", branch, "--from", base, "--json", *extra, "--project", str(self.root))
        data = json.loads(out)
        return code, data, err

    def codes(self, data):
        return sorted((f["code"], f["subject"]) for f in data["findings"])

    def test_clean_work(self):
        self.write("src/a.py", "x = 1\n")
        self.write("e2e/flow.txt", "task permission\n")
        self.commit("add a", SOL)
        code, data, _ = self.check()
        self.assertEqual(code, 0)
        self.assertTrue(data["clean"])
        self.assertEqual(data["commits"], 1)
        self.assertEqual(data["added"], ["e2e/flow.txt", "src/a.py"])

    def test_findings(self):
        self.write("docs/x.md", "outside\n")
        self.write("key.pem", "secret\n")
        self.write("README.md", "changed\n")
        self.commit("several", SOL)
        self.write("src/b.py", "y = 2\n")
        self.commit("no trailer")
        code, data, _ = self.check()
        self.assertEqual(code, 1)
        codes = self.codes(data)
        self.assertIn(("create-not-permitted", "docs/x.md"), codes)
        self.assertIn(("create-forbidden", "key.pem"), codes)
        self.assertIn(("record-changed", "README.md"), codes)
        self.assertEqual([c for c, _ in codes].count("trailer-missing"), 1)
        self.assertNotIn(("create-not-permitted", "src/b.py"), codes)

    def test_trailer_by_display_name_is_accepted(self):
        self.write("src/a.py", "x = 1\n")
        self.commit("named", "Co-Authored-By: GPT-6.1 Sol <noreply@openai.com>")
        code, data, _ = self.check()
        self.assertEqual(code, 0, data)

    def test_registry_edit_on_a_step_branch(self):
        config = self.root / "sk8r.toml"
        config.write_text(config.read_text(encoding="utf-8").replace('"src/**", "tests/**"', '"**"'), encoding="utf-8")
        self.commit("widen", SOL)
        _, data, _ = self.check()
        self.assertIn(("record-changed", "sk8r.toml [teammates]"), self.codes(data))
        self.assertNotIn(("record-changed", "sk8r.toml [agents]"), self.codes(data))

    def test_work_merged_in_from_the_records_branch_is_not_flagged(self):
        # R2: the lead's record commit on main, merged into the step branch, is not the builder's.
        self.write("src/a.py", "x = 1\n")
        self.commit("work", SOL)
        self.git("switch", "-q", "main")
        self.write("docs/new.md", "record\n")
        self.write("README.md", "updated by the lead\n")
        self.commit("records update")
        self.git("switch", "-q", "phase-1-build")
        self.git("merge", "-q", "--no-ff", "main", "-m", "Merge main")
        code, data, _ = self.check()
        self.assertEqual(code, 0, data["findings"])
        self.assertEqual(data["commits"], 1)

    def test_lead_may_create_anything_but_never_create(self):
        self.git("switch", "-qc", "phase-1-lead", "phase-1")
        self.write("docs/anything.md", "ok\n")
        self.commit("lead", "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>")
        code, data, _ = self.check("phase-1-lead")
        self.assertEqual(code, 0, data["findings"])
        self.write(".env", "SECRET=1\n")
        self.commit("oops", "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>")
        _, data, _ = self.check("phase-1-lead")
        self.assertEqual(self.codes(data), [("create-forbidden", ".env")])

    def test_states(self):
        _, data, _ = self.check()
        self.assertEqual([i["code"] for i in data["info"]], ["no-commits-yet"])
        self.write("src/a.py", "x = 1\n")
        self.commit("work", SOL)
        self.git("switch", "-q", "phase-1")
        self.git("merge", "-q", "--no-ff", "phase-1-build", "-m", "Merge step")
        code, data, _ = self.check()
        self.assertEqual(code, 0)
        self.assertEqual([i["code"] for i in data["info"]], ["already-merged"])

    def test_refusals(self):
        for args, refused in (
            (("nope", "phase-1"), "branch-missing"),
            (("phase-1-build", "nope"), "base-missing"),
            (("phase-1", "main"), "no-claim"),
        ):
            code, data, _ = self.check(*args)
            self.assertEqual((code, data["refused"]["code"]), (1, refused))
        code, _, err = run_cli("step", "check", "nope", "--from", "phase-1", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("refused [branch-missing]", err)

    def test_without_agents(self):
        self.git("switch", "-q", "main")
        write_config(self.root, 'schema_version = 1\n[project]\nname = "demo"\n')
        self.commit("no team")
        self.git("switch", "-q", "phase-1-build")
        self.write("anywhere/x.md", "x\n")
        self.write("TODO.md", PLAN + "- [ ] more\n")
        self.commit("work", "Co-Authored-By: someone gpt-6.1-sol")
        _, data, _ = self.check()
        self.assertEqual([i["code"] for i in data["info"]], ["permissions-not-configured"])
        self.assertEqual(self.codes(data), [("record-changed", "TODO.md")])

    def test_text_output(self):
        self.write("docs/x.md", "outside\n")
        self.commit("outside", SOL)
        code, out, _ = run_cli("step", "check", "phase-1-build", "--from", "phase-1", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("Assignee: gpt-6.1-sol", out)
        self.assertIn("create-not-permitted: docs/x.md was added outside gpt-6.1-sol's may_create", out)
        self.assertFalse(Path(self.root / "nothing-written").exists())
