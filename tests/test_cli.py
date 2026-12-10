import argparse
import contextlib
import io
import os
import subprocess
import sys
import unittest
from unittest import mock

from support import SAMPLE_CONFIG, TempDirTestCase, init_repo, write_config

from sk8r import __version__
from sk8r.cli import COMMAND_GROUPS, build_parser, main


def run_cli(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(argv))
        except SystemExit as exc:  # argparse exits for --version, --help and usage errors
            code = exc.code if isinstance(exc.code, int) else 1
    return code, out.getvalue(), err.getvalue()


class GroupedHelpTests(unittest.TestCase):
    def test_every_command_is_in_exactly_one_group(self):
        parser = build_parser()
        commands = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction))
        grouped = [name for names in COMMAND_GROUPS.values() for name in names]
        self.assertEqual(sorted(grouped), sorted(commands.choices))
        self.assertEqual(len(grouped), len(set(grouped)))

    def test_help_lists_the_commands_under_their_headings(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            main(["--help"])
        text = out.getvalue()
        self.assertIn("<command> ...", text)
        self.assertNotIn("positional arguments", text)
        for heading, names in COMMAND_GROUPS.items():
            section = text.split(f"\n{heading}:\n", 1)[1].split("\n\n", 1)[0]
            self.assertEqual([line.split()[0] for line in section.splitlines() if line[2] != " "], list(names))


class CliTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(self.tmp)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_version(self):
        code, out, _ = run_cli("--version")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), f"sk8r {__version__}")

    def test_usage_errors_exit_2(self):
        self.assertEqual(run_cli()[0], 2)
        self.assertEqual(run_cli("config")[0], 2)
        self.assertEqual(run_cli("bogus")[0], 2)

    def test_top_level_help_opens_with_two_setup_previews(self):
        code, out, err = run_cli("--help")
        self.assertEqual((code, err), (0, ""))
        opening, catalogue = out.split("options:", 1)
        self.assertIn("Run your projects and carry context between AI coding sessions.\n\nPreview", opening)
        self.assertIn("Preview a briefing and plan with sk8r pack init --dry-run\n", opening)
        self.assertIn("Preview app setup and launch checks with sk8r run --dry-run\n", opening)
        self.assertLess(opening.index("sk8r pack init"), opening.index("sk8r run"))
        self.assertIn("Handoff:\n  pack", catalogue)

    def test_action_help_starts_with_the_action_and_shows_its_options(self):
        for command, action, description, option, omitted in (
            ("pack", "init", "Set up the project briefing", "--general", "--check"),
            ("team", "refresh", "Refresh the team agreement", "--check", "--lead"),
        ):
            with self.subTest(command=command, action=action):
                code, out, err = run_cli(command, action, "--help")
                self.assertEqual(code, 0, err)
                self.assertTrue(out.startswith(f"usage: sk8r {command} {action} "), out)
                self.assertIn(description, out)
                self.assertIn(option, out)
                self.assertNotIn(omitted, out)
                self.assertIn(f"usage: sk8r {command} ", run_cli(command, "-h")[1])

    def test_config_check_valid(self):
        root = init_repo(self.tmp / "repo")
        write_config(root, SAMPLE_CONFIG)
        (root / "backend").mkdir()
        code, out, err = run_cli("config", "check", "--project", str(root / "backend"))
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertIn("is valid (schema 1)", out)
        # No commits and no main: the inferred branch is the one HEAD points to, which follows
        # this machine's init.defaultBranch, so read it rather than assume "main" or "master".
        head = subprocess.run(
            ["git", "symbolic-ref", "--short", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
        self.assertIn(f"project: sample (records branch: {head} (inferred))", out)
        self.assertIn("  dev: Backend, worker and the app", out)
        self.assertIn(
            "tabs: backend (backend, 2 commands), worker (backend, 1 command), app (frontend, 1 command)", out
        )
        self.assertIn("requires: frontend/package.json", out)
        self.assertIn("variants: phone", out)
        self.assertIn("  web\n    tabs: server (., 1 command)", out)

    def test_config_check_uses_current_folder(self):
        root = init_repo(self.tmp / "repo")
        write_config(root, 'schema_version = 1\n[project]\nname = "here"\n')
        previous = os.getcwd()
        os.chdir(root)
        self.addCleanup(os.chdir, previous)
        code, out, _ = run_cli("config", "check")
        self.assertEqual(code, 0)
        self.assertIn("run profiles: none", out)

    def test_config_check_invalid_exits_1(self):
        root = init_repo(self.tmp / "repo")
        write_config(root, 'schema_version = 1\n[project]\nnmae = "p"\n')
        code, out, err = run_cli("config", "check", "--project", str(root))
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("has 2 problems:", err)
        self.assertIn("project.nmae: unknown key; did you mean 'name'?", err)
        self.assertIn("project.name: is required", err)

    def test_commands_outside_git_suggest_opening_or_initializing_a_repo(self):
        commands = [("config", "check"), ("run", "--dry-run"), ("pack", "init", "--dry-run")]
        for args in commands:
            with self.subTest(command=args):
                code, _, err = run_cli(*args, "--project", str(self.tmp))
                self.assertEqual(code, 1)
                self.assertIn("not inside a Git repository", err)
                self.assertIn("Open the project's Git repository", err)
                self.assertIn("`git init`", err)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_bare_setup_points_to_profile_list_before_opening_a_repository(self):
        code, out, err = run_cli("setup", "--project", str(self.tmp))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("`sk8r start --list`", err)
        self.assertIn("`sk8r setup PROFILE`", err)

    def test_module_entry_point(self):
        completed = subprocess.run(
            [sys.executable, "-m", "sk8r", "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout, f"sk8r {__version__}\n")


if __name__ == "__main__":
    unittest.main()
