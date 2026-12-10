import json
import re
import shlex
import unittest
from importlib import resources
from unittest import mock

from test_cli import run_cli

from sk8r import __version__
from sk8r.cli import build_parser
from sk8r.guide import load_guide


class GuideTests(unittest.TestCase):
    def test_text_is_packaged_markdown_without_repository_access(self):
        text = resources.files("sk8r").joinpath("guide.md").read_text(encoding="utf-8")
        with mock.patch("sk8r.cli.find_root", side_effect=AssertionError("repository access")):
            code, out, err = run_cli("guide")
        self.assertEqual((code, out, err), (0, text, ""))

    def test_json_versions_and_exact_template_consistency(self):
        code, out, err = run_cli("guide", "--json")
        self.assertEqual((code, err), (0, ""))
        data = json.loads(out)
        self.assertEqual(set(data), {"guide_version", "sk8r_version", "steps", "rules", "text"})
        self.assertEqual(data, load_guide())
        self.assertEqual(data["guide_version"], 20)
        self.assertEqual(data["sk8r_version"], __version__)
        self.assertIn("(version 20)", data["text"])
        sections = data["text"].split("## Steps\n")[1].split("## Rules\n")
        self.assertEqual("\n".join(f"{i}. {step}" for i, step in enumerate(data["steps"], 1)), sections[0].strip())
        self.assertEqual([f"- {rule}" for rule in data["rules"]], sections[1].strip().splitlines())
        self.assertEqual(len(data["steps"]), 8)
        self.assertEqual(len(data["rules"]), 12)

    def test_help_and_usage(self):
        self.assertIn("guide", run_cli("--help")[1])
        self.assertIn("--json", run_cli("guide", "--help")[1])
        self.assertEqual(run_cli("guide", "--unknown")[0], 2)
        self.assertEqual(run_cli("guide", "unexpected")[0], 2)

    def test_oversized_guide_version_is_rejected(self):
        text = resources.files("sk8r").joinpath("guide.md").read_text(encoding="utf-8")
        damaged = text.replace("(version 20)", "(version " + "9" * 5000 + ")")
        with mock.patch("sk8r.guide.resources.files") as files:
            files.return_value.joinpath.return_value.read_text.return_value = damaged
            code, out, err = run_cli("guide")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("guide template needs a version of at most nine digits", err)

    def test_every_documented_command_and_flag_is_accepted_by_parser(self):
        text = load_guide()["text"]
        parser = build_parser()
        snippets = re.findall(r"`([^`]+)`", text)
        commands = [snippet for snippet in snippets if snippet.startswith("sk8r ")]
        self.assertGreaterEqual(len(commands), 10)
        for command in commands:
            with self.subTest(command=command):
                # Placeholders stand for ordinary positional/option values, never commands.
                concrete = re.sub(r"<[^>]+>", "example", command)
                parser.parse_args(shlex.split(concrete)[1:])
        # Bare flag references must also occur in a validated full command.
        flags = set(re.findall(r"(?<![\w-])--[a-z][a-z-]*", text))
        command_flags = set(re.findall(r"(?<![\w-])--[a-z][a-z-]*", " ".join(commands)))
        self.assertEqual(flags, command_flags)

    def test_import_instructions(self):
        step = load_guide()["steps"][4]
        for text in (
            "Ctrl+R",
            "settings are skipped",
            "Settings > Projects > Actions",
            "sk8r remembers the project id",
            "--t3-defaults",
            "sk8r undo",
            "In `tool`-only mode, warn that the buttons will not be visible",
        ):
            self.assertIn(text, step)

    def test_guide_offers_terminal_and_t3_setup_paths(self):
        guide = load_guide()
        opening = guide["text"].split("## Steps", 1)[0]
        for text in ("standalone Codex", "Claude Code", "`t3_project_list` only in T3 Code", "`--t3 off`"):
            self.assertIn(text, opening)
        preview, approve = guide["steps"][1:3]
        self.assertIn("If the user wants buttons in T3 Code, match the repository folder", preview)
        self.assertIn("`sk8r run --t3 off --dry-run --json`", preview)
        self.assertIn("the same command with the same choices", approve)
        self.assertIn("`--t3 off` when the preview used it", approve)

    def test_approval_and_preservation_instructions(self):
        data = load_guide()
        self.assertIn("stop until it is resolved", data["steps"][0])
        self.assertIn("stderr", data["steps"][1])
        self.assertIn("Skip the update", data["steps"][4])
        self.assertIn("including scripts without an id", data["steps"][4])
        self.assertIn("after approval", data["steps"][4])
        self.assertIn("whole list", data["steps"][4])
        self.assertIn("Never stop, kill or reuse", " ".join(data["rules"]))

    def test_work_repo_instructions(self):
        code, out, err = run_cli("guide", "--json")
        self.assertEqual((code, err), (0, ""))
        data = json.loads(out)
        rule = next(rule for rule in data["rules"] if "work or client repo" in rule)
        self.assertIn("check the team's rules", rule)
        self.assertIn("https://github.com/code-kasha/sk8r/blob/main/docs/work-repos.md", rule)
        self.assertIn("never stage, commit or merge sk8r's files", rule)
        self.assertIn("or edit an existing `AGENTS.md` or `CLAUDE.md` for sk8r", rule)

    def test_agents_kit_instructions(self):
        data = load_guide()
        step = data["steps"][6]
        for text in (
            "Propose the teammate tables in `sk8r.toml` for the user to review.",
            "The lead writes them only after the user approves.",
            "sk8r team init --lead <identifier> --dry-run",
            "only after approval",
            "sk8r brief",
            "sk8r step check",
        ):
            self.assertIn(text, step)
        rules = " ".join(data["rules"])
        self.assertIn("Claims and the registry belong to the lead.", rules)
        self.assertIn("without editing the registry or claims", rules)
        self.assertIn("only after the user approved its plan", rules)

    def test_general_project_instructions(self):
        data = load_guide()
        self.assertIn("For a project without code, go to step 8", data["text"].split("## Steps")[0])
        step = data["steps"][7]
        for text in (
            "(a side project, a job search, a learning plan)",
            "sk8r pack init --general --master <name> --model <name> --dry-run",
            "write them only after the user approves",
            "draft the briefing and plan, and show them for review",
            "sk8r checkpoint save <label> --dry-run",
            "sk8r checkpoint switch <label> --dry-run",
            "only after the user approved that plan",
            "the user reviews and publishes",
        ):
            self.assertIn(text, step)
        rules = " ".join(data["rules"])
        self.assertIn("run `sk8r checkpoint guard` and stop unless it exits 0", rules)
        self.assertIn("only when the user accepted losing the links", rules)

    def test_pulse_setup_and_session_instructions(self):
        guide = load_guide()
        self.assertIn("includes a Pulse by default", guide["steps"][1])
        self.assertIn("sk8r pack init --no-pulse --dry-run", guide["steps"][1])
        rule = next(rule for rule in guide["rules"] if rule.startswith("When `[plan] pulse` is set"))
        for text in (
            "run `sk8r pulse` at the start of the chat",
            "Leave the generated block to sk8r",
            "On the records branch the lead sets Next",
            "`sk8r pulse add",
            "`sk8r pulse done",
            "fix and commit the records before starting a new step",
            "commit the setup files before running `sk8r pulse`",
        ):
            self.assertIn(text, rule)


if __name__ == "__main__":
    unittest.main()
