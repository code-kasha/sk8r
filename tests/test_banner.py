import io
import os
import re
import unittest
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from support import run_cli

from sk8r import __version__, banner
from sk8r._mark import ROWS, WIDTH


class TerminalOutput(io.StringIO):
    def isatty(self):
        return True


class BannerTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, clear=True))
        self.enterContext(patch("sys.stdin", TerminalOutput()))

    def terminal_cli(self, *args):
        from sk8r.cli import main

        out, err = TerminalOutput(), io.StringIO()
        with patch("sys.stdout", out), patch("sys.stderr", err):
            try:
                code = main(list(args))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def assert_layout(self, out):
        labels = (
            f"sk8r {__version__}",
            "Keep your momentum",
            "Windows: used daily. Linux: used under WSL.",
            "Linux and macOS: automated tests each release.",
        )
        self.assertEqual(out, "".join(f"{row:<30}   {label}\n" for row, label in zip(ROWS, labels, strict=True)))
        self.assertTrue(all(len(line) <= 80 for line in out.splitlines()))

    def test_version_terminal_has_coral_art_and_dim_labels(self):
        with patch.object(banner.sys, "platform", "linux"):
            code, out, err = self.terminal_cli("--version")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.count("\x1b[38;2;255;122;89m"), 4)
        for line, dim in zip(out.splitlines(), (True, False, True, True), strict=True):
            self.assertEqual("\x1b[2m" in line, dim)
        self.assert_layout(re.sub(r"\x1b\[[\d;]+m", "", out))

    def test_bare_command_keeps_usage_and_exit_status(self):
        expected_code, piped, expected_usage = run_cli()
        with patch.dict(os.environ, {"NO_COLOR": "1"}):
            code, out, usage = self.terminal_cli()
        self.assertEqual((expected_code, piped), (2, ""))
        self.assertEqual((code, usage), (2, expected_usage))
        self.assert_layout(out)

    def test_no_color_bypasses_windows_console_setup(self):
        with (
            patch.dict(os.environ, {"NO_COLOR": "1"}),
            patch.object(banner.sys, "platform", "win32"),
            patch.object(banner, "_windows_vt") as windows_vt,
        ):
            code, out, err = self.terminal_cli("--version")
        windows_vt.assert_not_called()
        self.assertEqual((code, err), (0, ""))
        self.assert_layout(out)

    def test_windows_vt_failure_prints_the_plain_banner(self):
        with (
            patch.object(banner.sys, "platform", "win32"),
            patch.object(banner, "_windows_vt", return_value=nullcontext(False)) as windows_vt,
        ):
            code, out, err = self.terminal_cli("--version")
        windows_vt.assert_called_once_with()
        self.assertEqual((code, err), (0, ""))
        self.assert_layout(out)

    def test_redirected_streams_have_version_line_only(self):
        self.assertEqual(run_cli("--version"), (0, f"sk8r {__version__}\n", ""))
        with patch("sys.stdin", io.StringIO()):
            self.assertEqual(self.terminal_cli("--version"), (0, f"sk8r {__version__}\n", ""))

    def test_agent_hook_and_help_invocations_skip_banner(self):
        for name in ("CODEX_THREAD_ID", "CLAUDECODE", "T3CODE_THREAD_ID", "GIT_INDEX_FILE"):
            with self.subTest(name=name), patch.dict(os.environ, {name: "1"}):
                self.assertEqual(self.terminal_cli("--version"), (0, f"sk8r {__version__}\n", ""))
        code, out, err = self.terminal_cli("--help")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(re.sub(r"\x1b\[[\d;]+m", "", out).startswith("usage: sk8r "))

    def test_shipped_art_matches_the_approved_png_and_rows(self):
        source = Path(__file__).resolve().parents[1] / "assets/brand/mark.png"
        self.assertEqual(
            sha256(source.read_bytes()).hexdigest(), "f2eea339e2503e1bf9eeb00f4055230f839d7b62ad565f691ade79661707433b"
        )
        self.assertEqual((WIDTH, len(ROWS)), (30, 4))
        art = "\n".join(row.ljust(WIDTH) for row in ROWS)
        self.assertEqual(
            sha256(art.encode()).hexdigest(), "12a7a7cd2b519192bbcb33d6dbb7613ed2047d33ff18dcdde737036fef54d1f1"
        )
