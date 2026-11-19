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
        self.assertEqual(data["guide_version"], 11)
        self.assertEqual(data["sk8r_version"], __version__)
        self.assertIn("(version 11)", data["text"])
        sections = data["text"].split("## Steps\n")[1].split("## Rules\n")
        self.assertEqual([f"{i}. {step}" for i, step in enumerate(data["steps"], 1)], sections[0].strip().splitlines())
        self.assertEqual([f"- {rule}" for rule in data["rules"]], sections[1].strip().splitlines())
        self.assertEqual(len(data["steps"]), 7)
        self.assertEqual(len(data["rules"]), 9)

    def test_help_and_usage(self):
        self.assertIn("guide", run_cli("--help")[1])
        self.assertIn("--json", run_cli("guide", "--help")[1])
        self.assertEqual(run_cli("guide", "--unknown")[0], 2)
        self.assertEqual(run_cli("guide", "unexpected")[0], 2)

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
            "T3 has no import for it",
            "sk8r remembers the project id",
            "--t3-defaults",
            "sk8r undo",
            "In `tool`-only mode, warn that the buttons will not be visible",
        ):
            self.assertIn(text, step)

    def test_approval_and_preservation_instructions(self):
        data = load_guide()
        self.assertIn("stop until it is resolved", data["steps"][0])
        self.assertIn("stderr", data["steps"][1])
        self.assertIn("Skip the update", data["steps"][4])
        self.assertIn("including scripts without an id", data["steps"][4])
        self.assertIn("after approval", data["steps"][4])
        self.assertIn("whole list", data["steps"][4])
        self.assertIn("Never stop, kill or reuse", " ".join(data["rules"]))

    def test_agents_kit_instructions(self):
        data = load_guide()
        step = data["steps"][6]
        for text in (
            "sk8r team init --lead <identifier> --dry-run",
            "only after approval",
            "sk8r brief",
            "sk8r step check",
        ):
            self.assertIn(text, step)
        self.assertIn("never add teammates or claims yourself", " ".join(data["rules"]))


if __name__ == "__main__":
    unittest.main()
