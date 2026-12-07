import io
import json
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import FrozenInstanceError
from typing import Any
from unittest import mock

from support import SAMPLE_CONFIG, TempDirTestCase, init_repo, symlink_or_skip, write_config

from sk8r.cli import main
from sk8r.config import load_config
from sk8r.start import PlanError, build_plan, describe_plan, prepare_plan


class LaunchTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo with spaces")
        write_config(self.root, SAMPLE_CONFIG)
        self.config = load_config(self.root)
        self.programs = mock.patch("sk8r.doctor.which", return_value="/mock/program")
        self.programs.start()
        self.addCleanup(self.programs.stop)

    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["start", "--project", str(self.root), *args])
        return code, out.getvalue(), err.getvalue()

    def ready(self):
        (self.root / "backend").mkdir()
        (self.root / "frontend").mkdir()
        (self.root / "frontend/package.json").write_text("{}", encoding="utf-8")

    def test_pure_immutable_ordered_replacements(self):
        with mock.patch("pathlib.Path.resolve", side_effect=AssertionError("filesystem access")):
            plan = build_plan(self.config, "dev", "phone")
        self.assertEqual([t.title for t in plan.tabs], ["backend", "worker", "app"])
        self.assertEqual(plan.tabs[0].commands[-1][-1], "0.0.0.0:8000")
        self.assertEqual(plan.tabs[1].commands, self.config.run["dev"].tabs[1].commands)
        self.assertEqual(plan.tabs[2].commands, (("pnpm", "app"),))
        self.assertEqual(self.config.run["dev"].tabs[2].commands, (("pnpm", "web"),))
        untyped: Any = plan  # so the type checker allows the assignment the dataclass rejects
        with self.assertRaises(FrozenInstanceError):
            untyped.profile = "other"

    def test_missing_requirement_blocks_output_and_reports_hint(self):
        code, _out, err = self.cli("dev", "--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("profile: dev", _out)
        self.assertIn("frontend/package.json", err)
        self.assertIn(f"    Fix: {self.config.run['dev'].hint}\n", err)

    def test_unknown_names(self):
        for profile, variant, expected in [
            ("oops", None, "dev, web"),
            ("dev", "oops", "phone"),
            ("web", "oops", "none"),
        ]:
            with self.subTest(profile=profile, variant=variant), self.assertRaisesRegex(PlanError, expected):
                build_plan(self.config, profile, variant)

    def test_listing_and_non_launch(self):
        self.assertEqual(self.cli(), self.cli("--list"))
        self.assertIn("phone: Served on the network", self.cli()[1])
        self.ready()
        dry = self.cli("dev", "phone", "--dry-run")
        with mock.patch("sk8r.launchers.launch", return_value="Started mocked terminal") as launch:
            normal = self.cli("dev", "phone")
            launch.assert_called_once()
        self.assertEqual(dry[0], 0)
        self.assertEqual(normal[0], 0)
        self.assertTrue(
            dry[1].startswith("profile:dev:\n  ok [profile-ready] Paths and command programs are available.\n")
        )
        self.assertNotIn("Fix:", dry[1])
        self.assertIn(describe_plan(build_plan(self.config, "dev", "phone"), self.root), dry[1])
        self.assertEqual(normal[2], "")
        self.assertIn(str(self.root), dry[1])

    def test_print_fallback_prints_plan_once(self):
        self.ready()
        expected = describe_plan(prepare_plan(self.config, "dev"), self.root)
        with (
            mock.patch("sk8r.launchers.select_launcher", return_value="print"),
            mock.patch("sk8r.launchers.invoke") as invoke,
        ):
            code, out, err = self.cli("dev")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, expected + "\nNo terminal started (print fallback). Run the commands above manually.\n")
        invoke.assert_not_called()

    def test_explicit_unavailable_launchers(self):
        self.ready()
        for launcher, platform, tools in [("tmux", "linux", "tmux"), ("wt", "win32", "wt and pwsh")]:
            with (
                self.subTest(launcher=launcher),
                mock.patch("sk8r.launchers.sys.platform", platform),
                mock.patch("sk8r.launchers.which", return_value=None),
                mock.patch("sk8r.launchers.invoke") as invoke,
            ):
                code, _out, err = self.cli("dev", "--launcher", launcher, "--no-check")
                self.assertEqual(code, 1)
                self.assertEqual(err, f"sk8r: launcher {launcher!r} unavailable on {platform}; requires {tools}\n")
                invoke.assert_not_called()

    def test_arguments_round_trip(self):
        from pathlib import PurePosixPath

        from sk8r.start import LaunchPlan, PlannedTab

        args = ("echo", "", "two words", '"quote"', "$HOME", ";", "line\nbreak", "é")
        plan = LaunchPlan("p", None, (PlannedTab("a", PurePosixPath("."), self.root, (args,)),))
        line = describe_plan(plan).splitlines()[-1]
        self.assertEqual(json.loads(line.split(": ", 1)[1]), list(args))

    def test_default_directory_resolved(self):
        plan = prepare_plan(self.config, "web")
        self.assertEqual(plan.tabs[0].folder, self.root)

    def test_usage_errors(self):
        for args in [("--list", "dev"), ("--dry-run",)]:
            with self.assertRaises(SystemExit) as caught:
                self.cli(*args)
            self.assertEqual(caught.exception.code, 2)

    def test_unknown_cli_names(self):
        for args in [("unknown",), ("dev", "unknown")]:
            code, out, err = self.cli(*args, "--dry-run")
            self.assertEqual((code, out), (1, ""))
            self.assertIn("unknown", err)

    def test_missing_and_file_folders(self):
        (self.root / "frontend").mkdir()
        (self.root / "frontend/package.json").touch()
        (self.root / "backend").touch()
        code, _out, err = self.cli("dev", "--dry-run")
        self.assertEqual(code, 1)
        for title in ("backend", "worker"):
            self.assertIn(title, err)
        self.assertIn("dir 'backend'", err)

    def test_link_escape_context(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        symlink_or_skip(self, self.root / "backend", outside)
        (self.root / "frontend").mkdir()
        (self.root / "frontend/package.json").touch()
        with self.assertRaisesRegex(ValueError, "tab.*backend.*dir.*backend.*through a link"):
            prepare_plan(self.config, "dev")

    def test_missing_folder(self):
        (self.root / "frontend").mkdir()
        (self.root / "frontend/package.json").touch()
        code, _out, err = self.cli("dev", "--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("tab 'backend' dir 'backend'", err)
        self.assertIn("tab 'worker' dir 'backend'", err)

    def test_empty_description_and_help(self):
        self.assertIn("  web\n", self.cli()[1] + "\n")
        from sk8r.cli import build_parser

        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            build_parser().parse_args(["start", "--help"])
        for text in ("profile to launch", "optional variant", "list profiles", "validate and print", "a folder inside"):
            self.assertIn(text, out.getvalue())

    def test_requirement_link_context(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        symlink_or_skip(self, self.root / "frontend", outside)
        with self.assertRaisesRegex(ValueError, "requires.*frontend/package.json.*through a link"):
            prepare_plan(self.config, "dev")
