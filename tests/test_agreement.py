"""Step 4.5: `sk8r team init`, `sk8r team refresh` and the agreement findings."""

import json
import subprocess
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from support import TempDirTestCase, init_repo, run_cli, write_config

from sk8r.agreement import END, START, current_block, place, render_agreement
from sk8r.config import parse_config

BASE = 'schema_version = 1\n[project]\nname = "demo"\n'
TEAM = """
[teammates.claude-opus-5-5]
display_name = "Claude Opus 5.5"
maker = "Anthropic"
role = "Orchestrator"

[teammates.gpt-6-1-sol]
display_name = "GPT-6.1 Sol"
model = "gpt-6.1-sol"
maker = "OpenAI"
role = "Builder | tests"
may_create = ["src/**", "tests/**"]

[teammates.astra]
display_name = "GPT-6 Astra"
maker = "OpenAI"
active = false
"""


def parse(text):
    return parse_config(tomllib.loads(text), source=Path("sk8r.toml"))


class RenderTests(unittest.TestCase):
    def test_block_from_the_registry(self):
        config = parse(
            BASE
            + '[agents]\nlead = "claude-opus-5-5"\nentry_files = ["CLAUDE.md"]\nnever_create = [".env"]\nchecks = ["uv run ruff check"]\n'
            + TEAM
        )
        text = render_agreement(config, "main").decode()
        self.assertIn("**Lead:** Claude Opus 5.5 (`claude-opus-5-5`) owns the records", text)
        self.assertIn(
            "| `claude-opus-5-5` | Claude Opus 5.5 (Anthropic) | Orchestrator | anything except never-create (lead) |",
            text,
        )
        self.assertIn("| `gpt-6.1-sol` | GPT-6.1 Sol (OpenAI) | Builder \\| tests | `src/**`, `tests/**` |", text)
        self.assertIn("Former teammates (kept for history): GPT-6 Astra (`astra`).", text)
        self.assertIn("Nobody commits `.env`.", text)
        self.assertIn("**Checks before every commit:** `uv run ruff check`.", text)
        self.assertIn("change only on `main`", text)
        self.assertIn("`AGENTS.md`, `CLAUDE.md`", text)
        self.assertNotIn("{", text)
        self.assertEqual(text, render_agreement(config, "main").decode())  # no dates or hashes

    def test_empty_registry(self):
        text = render_agreement(parse(BASE + "[agents]\n"), "trunk").decode()
        self.assertIn("**Lead:** none yet.", text)
        self.assertIn("No teammates yet", text)
        self.assertIn("Tell your AI who should lead", text)
        self.assertIn("before the lead writes them", text)
        self.assertIn("No `never_create` patterns are set.", text)
        self.assertIn("none listed yet", text)
        self.assertIn("change only on `trunk`", text)

    def test_pulse_rule_is_scoped_to_projects_that_enable_it(self):
        settings = BASE + '[agents]\nentry_files = ["CLAUDE.md"]\n'
        disabled = render_agreement(parse(settings), "trunk")
        self.assertNotIn(b"**Pulse:**", disabled)

        enabled = render_agreement(parse(settings + '\n[plan]\npulse = "Current work"\n'), "trunk")
        rule = (
            b"- **Pulse:** run `sk8r pulse` at the start of a chat. The lead updates it with `sk8r pulse`\n"
            b"  on `trunk` and commits any repair before starting a new step.\n"
            b"  Leave the generated block to sk8r.\n"
        )
        self.assertEqual(enabled, disabled.replace(b"- **Steps:**", rule + b"- **Steps:**", 1))

    def test_wrap_up_applies_to_every_thread_and_respects_record_ownership(self):
        text = render_agreement(parse(BASE + "[agents]\n"), "trunk").decode()
        self.assertIn("Records** change only on `trunk`", text)
        self.assertIn("Builders and managers propose.", text)
        self.assertIn("The lead writes, as may a temporary lead within a user-approved lead grant.", text)
        self.assertIn("on request in every thread", text)
        self.assertIn("Commit work or list exactly what's uncommitted", text)
        self.assertIn("Update links", text)
        self.assertIn("Follow record rules for task edits", text)
        self.assertIn("date, changes, commit, commands run, platforms, results, gaps and open questions", text)
        self.assertIn("next-chat menu from log headings and user topics", text)
        self.assertIn("Ask how much context to load", text)

    def test_placement(self):
        body = b"BODY\n"
        self.assertEqual(place(b"", body), START + b"\nBODY\n" + END + b"\n")
        handwritten = b"# Rules\n\nMine.\n"
        self.assertTrue(place(handwritten, body).startswith(handwritten))
        start_here = b"# A\n<!-- sk8r:start-here -->\nread\n<!-- /sk8r:start-here -->\nAfter.\n"
        placed = place(start_here, body)
        self.assertEqual(placed, start_here.replace(b"After.\n", b"\n" + START + b"\nBODY\n" + END + b"\nAfter.\n"))
        again = place(placed, b"NEW\n")
        self.assertIn(b"\nNEW\n", again)
        self.assertEqual(current_block(again), b"NEW\n")
        self.assertIsNone(current_block(b"no markers"))
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            place(START + b"\n" + START + b"\n", body)


class TeamInitTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        write_config(self.root, BASE + TEAM)
        (self.root / "TODO.md").write_text("## Phase 1\n- [ ] a\n", encoding="utf-8")
        self.commit("start")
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

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)

    def team(self, *args):
        return run_cli("team", *args, "--project", str(self.root))

    def read(self, name):
        path = self.root / name
        return path.read_bytes() if path.exists() else None

    def content(self, name) -> bytes:
        data = self.read(name)
        assert data is not None, name
        return data

    def test_dry_run_then_yes(self):
        code, out, _ = self.team("init", "--lead", "claude-opus-5-5", "--claude-md", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("1. Add an [agents] table to sk8r.toml", out)
        self.assertIn("2. Create AGENTS.md with the team agreement block", out)
        self.assertIn("3. Create CLAUDE.md pointing to AGENTS.md", out)
        self.assertIsNone(self.read("AGENTS.md"))
        code, out, err = self.team("init", "--lead", "claude-opus-5-5", "--claude-md", "--yes")
        self.assertEqual(code, 0, err)
        config = tomllib.loads(self.content("sk8r.toml").decode())
        self.assertEqual(config["agents"], {"agreement": "AGENTS.md", "lead": "claude-opus-5-5"})
        self.assertIn(START, self.content("AGENTS.md"))
        self.assertEqual(
            self.read("CLAUDE.md"),
            b"<!-- sk8r:entry -->\n@AGENTS.md\n\nThe team agreement and project rules are in `AGENTS.md` "
            b"(imported above).\n<!-- /sk8r:entry -->\n",
        )
        self.assertIn("Undo with `sk8r undo`.", out)
        code, out, _ = self.team("init", "--yes")
        self.assertEqual((code, out.strip()), (0, "Nothing to change."))

    def test_init_defaults_to_no_claude_file(self):
        code, _, err = self.team("init", "--yes")
        self.assertEqual(code, 0, err)
        self.assertIsNone(self.read("CLAUDE.md"))

    def test_existing_files_are_kept(self):
        agents = b"# Project rules\r\n\r\nHandwritten.\r\n<!-- sk8r:start-here -->\r\nread\r\n<!-- /sk8r:start-here -->\r\nTail.\r\n"
        (self.root / "AGENTS.md").write_bytes(agents)
        (self.root / "CLAUDE.md").write_bytes(b"# Mine\n")
        code, out, err = self.team("init", "--yes")
        self.assertEqual(code, 0, err)
        self.assertIn("after the start-here block", out)
        new = self.content("AGENTS.md")
        head = agents.split(b"Tail.\r\n")[0]
        self.assertTrue(new.startswith(head))
        self.assertTrue(new.endswith(END + b"\r\nTail.\r\n"))
        self.assertNotIn(b"\n", new.replace(b"\r\n", b""))
        self.assertTrue(self.content("CLAUDE.md").startswith(b"# Mine\n<!-- sk8r:entry -->\n"))

    def test_lead_choices(self):
        code, _, err = self.team("init", "--lead", "nobody", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("'nobody' is not a teammate identifier", err)
        self.assertIsNone(self.read("AGENTS.md"))
        write_config(self.root, BASE + '[agents]\nlead = "gpt-6.1-sol"\n' + TEAM)
        code, out, _ = self.team("init", "--lead", "claude-opus-5-5", "--dry-run")
        self.assertIn("Keeping the configured lead: gpt-6.1-sol", out)
        write_config(self.root, BASE + TEAM)
        code, out, _ = self.team("init", "--dry-run")
        self.assertIn("No lead yet: pass --lead", out)

    def test_entry_files_setting(self):
        write_config(self.root, BASE + '[agents]\nentry_files = ["GEMINI.md"]\n' + TEAM)
        code, _, err = self.team("init", "--yes")
        self.assertEqual(code, 0, err)
        self.assertIsNone(self.read("CLAUDE.md"))
        self.assertIn(b"Read `AGENTS.md` first", self.content("GEMINI.md"))
        write_config(self.root, BASE + '[agents]\nagreement = "CLAUDE.md"\nentry_files = ["CLAUDE.md"]\n' + TEAM)
        code, _, err = self.team("init", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("same file", err)

    def test_refusals(self):
        code, _, err = self.team("init")
        self.assertEqual(code, 1)
        self.assertIn("confirmation required", err)
        self.assertIsNone(self.read("AGENTS.md"))
        (self.root / "sk8r.toml").unlink()
        code, _, err = self.team("init", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("No sk8r.toml yet", err)
        write_config(self.root, BASE + TEAM)
        (self.root / "AGENTS.md").write_bytes(START + b"\n" + START + b"\n")
        code, _, err = self.team("init", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("Ambiguous", err)

    def test_json_plan(self):
        code, out, _ = self.team("init", "--dry-run", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["team_init_version"], 1)
        self.assertEqual(len(data["plan"]), 2)

    def test_undo_reverses_init_and_refresh(self):
        before = {name: self.read(name) for name in ("sk8r.toml", "AGENTS.md", "CLAUDE.md")}
        (self.root / "AGENTS.md").write_bytes(b"# Mine\n")
        before["AGENTS.md"] = b"# Mine\n"
        self.assertEqual(self.team("init", "--lead", "claude-opus-5-5", "--yes")[0], 0)
        self.commit("adopt")
        config = self.root / "sk8r.toml"
        config.write_bytes(config.read_bytes().replace(b'role = "Orchestrator"', b'role = "Lead"'))
        self.assertEqual(self.team("refresh")[0], 0)
        self.assertIn(b"| Lead |", self.content("AGENTS.md"))
        config.write_bytes(config.read_bytes().replace(b'role = "Lead"', b'role = "Orchestrator"'))
        code, out, err = run_cli("undo", "--yes", "--project", str(self.root))
        self.assertEqual(code, 0, out + err)
        self.assertEqual({name: self.read(name) for name in before}, before)

    def test_refresh(self):
        code, _, err = self.team("refresh")
        self.assertEqual(code, 1)
        self.assertIn("no [agents] table", err)
        self.assertEqual(self.team("init", "--yes")[0], 0)
        self.commit("adopt")
        code, out, _ = self.team("refresh", "--check")
        self.assertEqual((code, out.strip()), (0, "AGENTS.md is already current."))
        config = self.root / "sk8r.toml"
        config.write_bytes(config.read_bytes() + b'\n[teammates.terra]\ndisplay_name = "Terra"\nmaker = "OpenAI"\n')
        code, _, err = self.team("refresh", "--check")
        self.assertEqual(code, 3)
        self.assertIn("stale", err)
        code, out, _ = self.team("refresh")
        self.assertEqual(code, 0)
        self.assertIn("Not staged.", out)
        self.assertIn(b"`terra`", self.content("AGENTS.md"))
        self.commit("terra")
        self.git("switch", "-qc", "step")
        code, out, _ = self.team("refresh")
        self.assertEqual(code, 0)
        self.assertIn("Skipped", out)
        self.git("switch", "-q", "main")
        (self.root / "AGENTS.md").write_bytes(b"# gone\n")
        code, _, err = self.team("refresh")
        self.assertEqual(code, 1)
        self.assertIn("has no single agreement block", err)

    def test_usage(self):
        for args in (("refresh", "--yes"), ("refresh", "--json"), ("--check",), ("--lead", "x"), ("init", "--check")):
            with self.subTest(args):
                self.assertEqual(self.team(*args)[0], 2)

    def test_large_block_warning(self):
        roles = "".join(
            f'\n[teammates.t{i}]\ndisplay_name = "Teammate {i}"\nmaker = "M"\nrole = "{"long role " * 20}"\n'
            for i in range(12)
        )
        write_config(self.root, BASE + roles)
        _, out, _ = self.team("init", "--dry-run")
        self.assertIn("agents-block-large", out)

        config = BASE + '[agents]\nagreement = "TEAM.md"\n'
        write_config(self.root, config + roles)
        code, out, _ = self.team("init", "--yes")
        self.assertEqual(code, 0)
        self.assertNotIn("agents-block-large", out)
        larger_roles = roles.replace("long role " * 20, "long role " * 70)
        write_config(self.root, config + larger_roles)
        _, out, _ = self.team("init", "--dry-run")
        self.assertIn("over 8000", out)
        code, _, err = self.team("refresh")
        self.assertEqual(code, 0)
        self.assertIn("over 8000", err)
        write_config(self.root, config + roles)
        code, _, err = self.team("refresh")
        self.assertEqual(code, 0)
        self.assertNotIn("agents-block-large", err)

        write_config(self.root, BASE)
        self.assertEqual(self.team("init", "--yes")[0], 0)
        write_config(self.root, BASE + "[agents]\n" + roles)
        code, _, err = self.team("refresh")
        self.assertEqual(code, 0)
        self.assertIn("over 4000", err)

    def test_doctor_findings(self):
        def codes():
            _, out, _ = run_cli("doctor", "--json", "--project", str(self.root))
            return {f["code"] for f in json.loads(out)["findings"]}

        write_config(self.root, BASE + '[agents]\nlead = "claude-opus-5-5"\nentry_files = ["CLAUDE.md"]\n' + TEAM)
        self.assertTrue({"agents-block-stale", "entry-file-missing"} <= codes())
        self.assertEqual(self.team("init", "--yes")[0], 0)
        self.assertFalse({"agents-block-stale", "entry-file-missing"} & codes())
        config = self.root / "sk8r.toml"
        config.write_bytes(config.read_bytes().replace(b'role = "Orchestrator"', b'role = "Lead"'))
        self.assertIn("agents-block-stale", codes())
