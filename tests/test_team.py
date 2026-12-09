"""Step 4.2: the teammate registry, its patterns, `sk8r team` and the agents findings."""

import json
import subprocess
import tomllib
import unittest
from pathlib import Path, PurePosixPath

from support import TempDirTestCase, init_repo, run_cli, write_config

from sk8r.config import ConfigError, parse_config
from sk8r.patterns import PatternError, matches, matches_any, validate_pattern
from sk8r.plan import parse_plan
from sk8r.team import gather_team, render_team, team_facts

HEADER = 'schema_version = 1\n[project]\nname = "p"\n'
TEAM = """
[agents]
lead = "claude-opus-5-5"
log = "log.md"
records = ["README.md", "research/**"]
never_create = [".env", "**/*.pem"]
checks = ["uv run ruff check", "uv run python -m unittest"]

[teammates.claude-opus-5-5]
display_name = "Claude Opus 5.5"
maker = "Anthropic"
role = "Orchestrator"
strengths = ["design", "review"]
delivery = "Claude in T3 Code"
email = "noreply@anthropic.com"

[teammates.gpt-6-1-sol]
display_name = "GPT-6.1 Sol"
model = "gpt-6.1-sol"
maker = "OpenAI"
role = "Builder"
may_create = ["src/**", "./tests/**"]
trailer = "GPT-6.1 Sol (gpt-6.1-sol) <noreply@openai.com>"

[teammates.astra]
display_name = "GPT-6 Astra"
maker = "OpenAI"
active = false
"""


def parse(text: str):
    return parse_config(tomllib.loads(text), source=Path("sk8r.toml"))


def issues(text: str) -> list[str]:
    with unittest.TestCase().assertRaises(ConfigError) as caught:
        parse(text)
    return [str(issue) for issue in caught.exception.issues]


class PatternTests(unittest.TestCase):
    def test_validation_normalizes_and_rejects(self):
        self.assertEqual(validate_pattern("./src/**"), "src/**")
        self.assertEqual(validate_pattern("**/*.pem"), "**/*.pem")
        for bad, why in (
            ("", "empty"),
            ("/etc/**", "absolute"),
            ("C:/x", "drive"),
            ("src\\**", "forward slashes"),
            ("a/../b", ".."),
            ("a//b", "empty segments"),
            ("src/", "empty segments"),
            ("**.pem", "whole segment"),
            (".", "inside the repository"),
        ):
            with self.subTest(bad), self.assertRaisesRegex(PatternError, why):
                validate_pattern(bad)

    def test_matching(self):
        cases = [
            ("src/**", "src/sk8r/team.py", True),
            ("src/**", "src", True),
            ("src/**", "tests/x.py", False),
            ("src/*", "src/a.py", True),
            ("src/*", "src/a/b.py", False),
            ("**/*.pem", "key.pem", True),
            ("**/*.pem", "a/b/key.pem", True),
            ("**/*.pem", "a/b/key.pem.txt", False),
            ("a/**/b", "a/b", True),
            ("a/**/b", "a/x/y/b", True),
            ("a/**/b", "a/x/y/c", False),
            ("README.md", "README.md", True),
            ("README.md", "docs/README.md", False),
            ("Readme.md", "README.md", False),  # case-sensitive everywhere
            ("docs/[ab].md", "docs/a.md", True),
            ("**", "anything/at/all", True),
        ]
        for pattern, path, expected in cases:
            with self.subTest(pattern=pattern, path=path):
                self.assertIs(matches(pattern, path), expected)

    def test_windows_style_paths(self):
        self.assertTrue(matches("src/**", "src\\sk8r\\team.py"))
        self.assertTrue(matches_any(("tests/**", "src/**"), ".\\src\\a.py"))
        self.assertFalse(matches_any((), "src/a.py"))


class RegistryConfigTests(unittest.TestCase):
    def test_full_registry(self):
        config = parse(HEADER + TEAM)
        agents = config.agents
        assert agents is not None
        self.assertEqual(agents.lead, "claude-opus-5-5")
        self.assertEqual(agents.agreement, PurePosixPath("AGENTS.md"))
        self.assertEqual(agents.entry_files, (PurePosixPath("CLAUDE.md"),))  # D27
        self.assertEqual(agents.never_create, (".env", "**/*.pem"))
        sol = config.teammates["gpt-6-1-sol"]
        self.assertEqual(sol.may_create, ("src/**", "tests/**"))
        self.assertTrue(sol.active)
        self.assertFalse(config.teammates["astra"].active)
        self.assertEqual(config.teammate("gpt-6.1-sol"), ("gpt-6-1-sol", sol))
        self.assertIsNone(config.teammate("gpt-6-1-sol"))  # the key is not the identifier when model is set
        self.assertEqual(
            config.records(),
            (
                "TODO.md",
                "docs/context-pack.md",
                "docs/context-pack-rules.md",
                "AGENTS.md",
                "CLAUDE.md",
                "log.md",
                "README.md",
                "research/**",
            ),
        )

    def test_trailers(self):
        config = parse(HEADER + TEAM)
        opus = config.teammates["claude-opus-5-5"]
        self.assertEqual(
            opus.trailer_text("claude-opus-5-5"), "Claude Opus 5.5 (claude-opus-5-5) <noreply@anthropic.com>"
        )
        sol = config.teammates["gpt-6-1-sol"]
        self.assertEqual(sol.trailer_text("gpt-6-1-sol"), "GPT-6.1 Sol (gpt-6.1-sol) <noreply@openai.com>")
        self.assertEqual(config.teammates["astra"].trailer_text("astra"), "GPT-6 Astra (astra) <email>")

    def test_without_agents_nothing_changes(self):
        config = parse(HEADER + '[teammates.sol]\ndisplay_name = "Sol"\nmaker = "OpenAI"\n')
        self.assertIsNone(config.agents)
        self.assertEqual(config.records(), ("TODO.md", "docs/context-pack.md", "docs/context-pack-rules.md"))

    def test_empty_agents_table_takes_defaults(self):
        config = parse(HEADER + "[agents]\n")
        self.assertIsNotNone(config.agents)
        assert config.agents is not None
        self.assertIsNone(config.agents.lead)
        self.assertEqual(config.agents.entry_files, (PurePosixPath("CLAUDE.md"),))

    def test_lead_must_be_an_active_teammate_identifier(self):
        self.assertIn(
            "agents.lead: 'gpt-6-1-sol' is not a teammate identifier (known: claude-opus-5-5, gpt-6.1-sol, astra)",
            issues(HEADER + TEAM.replace('lead = "claude-opus-5-5"', 'lead = "gpt-6-1-sol"')),
        )
        self.assertIn(
            "agents.lead: 'astra' is marked active = false; the lead must be active",
            issues(HEADER + TEAM.replace('lead = "claude-opus-5-5"', 'lead = "astra"')),
        )

    def test_invalid_values(self):
        found = issues(
            HEADER
            + "[agents]\nleed = 1\nrecords = ['../x', 'ok/**']\nentry_files = ['/abs']\nchecks = 'one'\n"
            + "[teammates.a]\ndisplay_name = 'A'\nmaker = 'M'\nactive = 'yes'\nstrengths = [1]\n"
            + "may_create = ['src\\**']\nrole = \"two\\nlines\"\n"
        )
        expected = [
            "agents.leed: unknown key; did you mean 'lead'?",
            "agents.records[1]: '../x' must not contain '..'",
            "agents.entry_files[1]: '/abs' must be relative to the repository, not absolute",
            "agents.checks: must be an array of strings, not a string",
            "teammates.a.active: must be true or false, not a string",
            "teammates.a.strengths[1]: must be a string, not an integer",
            "teammates.a.may_create[1]: 'src\\**' use forward slashes (/), not backslashes",
            "teammates.a.role: must be one line",
        ]
        for item in expected:
            self.assertIn(item, found)

    def test_identifiers_are_unique(self):
        found = issues(
            HEADER
            + "[teammates.a]\ndisplay_name='A'\nmaker='M'\nmodel='x'\n[teammates.b]\ndisplay_name='B'\nmaker='M'\nmodel='x'\n"
        )
        self.assertIn("teammates.b: identifier 'x' is also used by teammates.a; each must be unique", found)


class PlanWarningTests(unittest.TestCase):
    def test_inactive_assignee_and_task_may_create(self):
        config = parse(HEADER + TEAM)
        plan = parse_plan(
            "## Phase 1\n"
            "- [ ] old · `assigned_to: astra`\n"
            "- [x] done · `assigned_to: astra`\n"
            "- [ ] tests · `assigned_to: gpt-6.1-sol` · `may_create: frontend/test/**, docs/x.md`\n"
            "- [ ] bad · `assigned_to: gpt-6.1-sol` · `may_create: ../up, ok/**`\n",
            config,
        )
        codes = [(w.code, w.line) for w in plan.warnings]
        self.assertIn(("assignee-inactive", 2), codes)
        self.assertNotIn(("assignee-inactive", 3), codes)
        self.assertNotIn("unknown-teammate", [c for c, _ in codes])
        self.assertIn(("may-create-invalid", 5), codes)
        self.assertEqual(plan.tasks[2].may_create, ("frontend/test/**", "docs/x.md"))
        self.assertEqual(plan.tasks[3].may_create, ("ok/**",))


class TeamFactsTests(unittest.TestCase):
    PLAN = (
        "## Phase 1\n"
        "- [ ] build · `assigned_to: gpt-6.1-sol` · `branch: phase-1-build`\n"
        "- [ ] plan · `assigned_to: claude-opus-5-5`\n"
        "- [ ] stray · `assigned_to: someone-else`\n"
        "- [ ] nobody\n"
        "- [x] finished · `assigned_to: gpt-6.1-sol`\n"
    )

    def test_facts(self):
        data = team_facts(parse(HEADER + TEAM), self.PLAN)
        self.assertEqual(data["team_version"], 1)
        self.assertEqual(data["lead"], "claude-opus-5-5")
        opus, sol, astra = data["teammates"]
        self.assertTrue(opus["lead"])
        self.assertEqual(opus["may_create"], "anything except never_create")
        self.assertEqual(sol["may_create"], ["src/**", "tests/**"])
        self.assertEqual(sol["open_tasks"], [{"line": 2, "task": "build", "branch": "phase-1-build"}])
        self.assertFalse(astra["active"])
        self.assertEqual(data["unknown_assignees"], ["someone-else"])
        self.assertEqual(data["unassigned_open_tasks"], 1)
        self.assertEqual([w["code"] for w in data["warnings"]], ["unknown-teammate"])
        text = render_team(data)
        self.assertIn("Claude Opus 5.5 (claude-opus-5-5, Anthropic) [lead]", text)
        self.assertIn("GPT-6 Astra (astra, OpenAI) [inactive]", text)
        self.assertIn("L2: build (branch phase-1-build)", text)
        self.assertIn("Nobody commits: .env, **/*.pem", text)
        self.assertIn("Records (lead only, on the records branch):\n  TODO.md\n  docs/context-pack.md\n", text)
        self.assertIn("trailer: Co-Authored-By: GPT-6.1 Sol (gpt-6.1-sol) <noreply@openai.com>", text)

    def test_permissions_unconfigured_without_agents(self):
        data = team_facts(parse(HEADER + '[teammates.sol]\ndisplay_name = "Sol"\nmaker = "OpenAI"\n'), "")
        self.assertIsNone(data["teammates"][0]["may_create"])
        self.assertIn("may create: not configured (no [agents] table)", render_team(data))

    def test_text_caps_open_tasks_per_teammate_but_facts_keep_all(self):
        plan = self.PLAN + "".join(f"- [ ] Extra {n} · `assigned_to: gpt-6.1-sol`\n" for n in range(1, 7))
        data = team_facts(parse(HEADER + TEAM), plan)
        text = render_team(data)
        self.assertIn("open tasks: 7", text)
        self.assertIn("Extra 4\n      and 2 more; see `sk8r status`", text)
        self.assertNotIn("Extra 5", text)
        self.assertIn("L3: plan", text)
        self.assertEqual(data["teammates"][1]["open_tasks"][-1]["task"], "Extra 6")

    def test_unconfigured(self):
        data = team_facts(parse(HEADER), "")
        self.assertFalse(data["configured"])
        self.assertIn("No team configured.", render_team(data))


class TeamRepositoryTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        write_config(self.root, HEADER + TEAM)
        (self.root / "TODO.md").write_text(
            "## Phase 1\n- [ ] build · `assigned_to: gpt-6.1-sol` · `branch: phase-1-build`\n", encoding="utf-8"
        )
        self.commit("records")

    def git(self, *args):
        return subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        )

    def commit(self, message):
        self.git("add", ".")
        self.git("commit", "-qm", message)

    def test_cli_text_and_json(self):
        code, out, err = run_cli("team", "--project", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertIn("Source: working tree (main)", out)
        self.assertIn("Lead: claude-opus-5-5", out)
        code, out, err = run_cli("team", "--json", "--project", str(self.root))
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["team_version"], 1)
        self.assertEqual(data["teammates"][1]["identifier"], "gpt-6.1-sol")

    def test_step_branch_cannot_widen_its_permissions(self):
        # R1: off the records branch the committed registry is read, not the branch's sk8r.toml.
        self.git("switch", "-qc", "phase-1-build")
        config = self.root / "sk8r.toml"
        config.write_text(
            config.read_text(encoding="utf-8").replace('may_create = ["src/**", "./tests/**"]', 'may_create = ["**"]'),
            encoding="utf-8",
        )
        self.commit("widen")
        data = gather_team(self.root)
        self.assertTrue(data["source"].startswith("main@"))
        self.assertEqual(data["teammates"][1]["may_create"], ["src/**", "tests/**"])
        code, out, _ = run_cli("status", "--json", "--project", str(self.root))
        self.assertEqual(code, 0)
        # The edit itself is visible: status names the disagreeing registry.
        warning = next(w for w in json.loads(out)["warnings"] if w["code"] == "config-disagreement")
        self.assertIn("teammates", warning["message"])
        self.git("switch", "-q", "main")

    def test_status_reports_agents_disagreement(self):
        self.git("switch", "-qc", "other")
        config = self.root / "sk8r.toml"
        config.write_text(
            config.read_text(encoding="utf-8").replace('log = "log.md"', 'log = "notes.md"'), encoding="utf-8"
        )
        code, out, _ = run_cli("status", "--json", "--project", str(self.root))
        self.assertEqual(code, 0)
        warning = next(w for w in json.loads(out)["warnings"] if w["code"] == "config-disagreement")
        self.assertIn("agents", warning["message"])

    def test_doctor_agents_findings(self):
        def codes():
            code, out, err = run_cli("doctor", "--json", "--project", str(self.root))
            self.assertIn(code, (0, 1), err)
            return {f["code"]: f for f in json.loads(out)["findings"]}

        found = codes()
        self.assertIn("claim-branch-missing", found)
        self.assertIn("'phase-1-build'", found["claim-branch-missing"]["message"])
        self.assertNotIn("agents-lead-missing", found)
        self.git("branch", "phase-1-build")
        self.assertNotIn("claim-branch-missing", codes())
        config = self.root / "sk8r.toml"
        config.write_text(
            config.read_text(encoding="utf-8").replace('lead = "claude-opus-5-5"\n', ""), encoding="utf-8"
        )
        self.assertEqual(codes()["agents-lead-missing"]["level"], "warn")

    def test_doctor_quiet_without_agents(self):
        write_config(self.root, HEADER + '[teammates.sol]\ndisplay_name = "Sol"\nmodel = "gpt-6.1-sol"\nmaker = "O"\n')
        self.commit("no agents")
        code, out, err = run_cli("doctor", "--json", "--project", str(self.root))
        self.assertIn(code, (0, 1), err)
        found = {f["code"] for f in json.loads(out)["findings"]}
        self.assertFalse(found & {"claim-branch-missing", "agents-lead-missing"}, found)


if __name__ == "__main__":
    unittest.main()
