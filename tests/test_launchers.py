import base64
import shlex
import unittest
from pathlib import Path, PurePosixPath
from unittest.mock import Mock, patch

from sk8r import launchers as l
from sk8r.shortcuts import shortcut
from sk8r.start import LaunchPlan, PlannedTab


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.args = ("echo", "", "two words", "a'b", '"', ";", "$HOME", "`x`", "line\nbreak", "é")
        self.tab = PlannedTab("tests", PurePosixPath("."), Path("folder with spaces"), (self.args, ("echo", "done")))
        self.plan = LaunchPlan("test", None, (self.tab, self.tab))

    def test_windows_encoding(self):
        args = l.wt_arguments(self.plan)
        script = base64.b64decode(args[args.index("-EncodedCommand") + 1]).decode("utf-16le")
        self.assertEqual(script, l.powershell_script(self.tab))
        self.assertIn("'a''b'", script)
        self.assertIn("$LASTEXITCODE -ne 0", script)
        self.assertEqual(args.count(";"), 1)
        self.assertNotIn(str(self.tab.folder), args)
        for arg in self.args:
            self.assertIn(l.ps_quote(arg), script)

    def test_posix_roundtrip(self):
        self.assertEqual(shlex.split(shlex.join(self.args)), list(self.args))
        script = l.shell_script(self.tab)
        self.assertIn(shlex.join(self.args) + " && ", script)
        self.assertTrue(script.endswith('exec "${SHELL:-sh}"'))
        args = l.tmux_arguments(self.plan, "safe")
        self.assertEqual(args.count("-c"), 2)
        self.assertEqual(shlex.split(args[-1]), ["sh", "-c", script])

    def test_applescript(self):
        self.assertEqual(l.applescript_quote('a"\\\nb'), '"a\\"\\\\\\nb"')
        args = l.terminal_arguments(self.plan)
        self.assertEqual(args[:2], ["osascript", "-e"])
        self.assertEqual(args[-1].count("set launchedWindow to do script"), 2)
        self.assertIn(
            l.applescript_quote("cd " + shlex.quote(str(self.tab.folder)) + " && " + l.shell_script(self.tab)), args[-1]
        )

    def test_selection(self):
        for platform, expected in [("win32", "wt"), ("linux", "tmux"), ("darwin", "tmux")]:
            self.assertEqual(l.select_launcher("auto", platform, lambda _: "/tool"), expected)
            self.assertEqual(l.select_launcher("auto", platform, lambda _: None), "print")
        self.assertEqual(l.select_launcher("auto", "darwin", lambda n: n if n == "osascript" else None), "terminal")
        with self.assertRaisesRegex(l.LauncherError, "wt and pwsh"):
            l.select_launcher("wt", "linux", lambda _: "/tool")
        with self.assertRaisesRegex(l.LauncherError, "tmux"):
            l.select_launcher("tmux", "linux", lambda _: None)

    def test_name_and_conflict(self):
        name = l.session_name("odd .:é" * 50, self.plan)
        self.assertRegex(name, r"^sk8r-[A-Za-z0-9_-]+$")
        self.assertLess(len(name), 80)
        self.assertNotEqual(name, l.session_name("other", self.plan))
        with (
            patch.object(l, "select_launcher", return_value="tmux"),
            patch.object(l, "invoke", return_value=Mock(returncode=0)) as invoke,
        ):
            with self.assertRaisesRegex(l.LauncherError, "already exists"):
                l.launch(self.plan, "project")
            invoke.assert_called_once()

    def test_launch_and_fallback(self):
        with patch.object(l, "select_launcher", return_value="print"), patch.object(l, "invoke") as invoke:
            self.assertIn("manually", l.launch(self.plan, "project"))
            invoke.assert_not_called()
        with (
            patch.object(l, "select_launcher", return_value="tmux"),
            patch.object(l, "invoke", side_effect=[Mock(returncode=1), Mock(returncode=0)]) as invoke,
        ):
            self.assertIn("detached", l.launch(self.plan, "project"))
            self.assertEqual(invoke.call_count, 2)
        with (
            patch.object(l, "select_launcher", return_value="wt"),
            patch.object(l, "invoke", side_effect=FileNotFoundError),
        ):
            self.assertIn("manually", l.launch(self.plan, "project"))

    def test_missing_launcher_tool(self):
        for requested in ("auto", "wt"):
            with (
                self.subTest(requested=requested),
                patch.object(l, "select_launcher", return_value="wt"),
                patch.object(l, "invoke", side_effect=FileNotFoundError(2, "missing", "wt")) as invoke,
            ):
                if requested == "auto":
                    self.assertIn(
                        "Launcher disappeared; run the commands above manually.",
                        l.launch(self.plan, "project", requested),
                    )
                else:
                    with self.assertRaisesRegex(l.LauncherError, "launcher 'wt'.*missing tool: wt"):
                        l.launch(self.plan, "project", requested)
                invoke.assert_called_once()

    def test_shortcuts(self):
        self.assertIn("function start { sk8r start @args }", shortcut("powershell"))
        self.assertIn("Remove-Item Alias:start -Force -ErrorAction Stop", shortcut("powershell"))
        self.assertIn("Custom start alias exists", shortcut("powershell"))
        self.assertIn("propose adding this to $PROFILE", shortcut("powershell"))
        for shell in ("bash", "zsh"):
            self.assertIn('start() { sk8r start "$@"; }', shortcut(shell))
            self.assertIn(f"propose adding this to ~/.{shell}rc", shortcut(shell))


class ExecutionTests(unittest.TestCase):
    def test_powershell_shortcut_alias_and_arguments(self):
        import shutil
        import subprocess

        if not shutil.which("pwsh"):
            self.skipTest("pwsh is not installed")
        wrapper = shortcut("powershell")
        script = (
            "function sk8r { $args | ConvertTo-Json -Compress }; "
            + wrapper
            + "\nstart dev 'two words'\n"
            + "if ((Get-Command start).CommandType -ne 'Function') { exit 8 }\n"
            + "Set-Alias start Get-Date\n"
            + "try { . { "
            + wrapper
            + "\n}; exit 9 } catch { if ((Get-Alias start).Definition -ne 'Get-Date') { exit 10 } }"
        )
        result = subprocess.run(
            ["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('["start","dev","two words"]', result.stdout)

    def test_scripts_execute(self):
        import json
        import shutil
        import subprocess
        import sys
        import tempfile

        for shell in ("pwsh", "sh"):
            with self.subTest(shell=shell):
                if not shutil.which(shell):
                    self.skipTest(f"{shell} is not installed")
                with tempfile.TemporaryDirectory() as temp:
                    folder = Path(temp) / "space and 'quote"
                    folder.mkdir()
                    output = folder / "args.json"
                    marker = folder / "unexpected"
                    values = [
                        "two words",
                        "",
                        "it's",
                        'say "hi"',
                        "a;b",
                        "$HOME",
                        "`x`",
                        "%PATH%",
                        "x & y | z",
                        "end\\",
                        "é ü 中",
                        "-flag",
                        "*.py",
                        "(paren)",
                        "{brace}",
                        "@splat",
                    ]
                    writer = 'import json,sys,pathlib; pathlib.Path("args.json").write_text(json.dumps(sys.argv[1:]),encoding="utf-8")'
                    tab = PlannedTab(
                        "test",
                        PurePosixPath("."),
                        folder,
                        (
                            (sys.executable, "-c", writer, *values),
                            (sys.executable, "-c", "import sys; sys.exit(7)"),
                            (sys.executable, "-c", 'from pathlib import Path; Path("unexpected").touch()'),
                        ),
                    )
                    if shell == "pwsh":
                        encoded = base64.b64encode(
                            (l.powershell_script(tab) + "\nexit $LASTEXITCODE").encode("utf-16le")
                        ).decode()
                        args = [shell, "-NoLogo", "-NoProfile", "-EncodedCommand", encoded]
                    else:
                        args = [shell, "-c", l.shell_script(tab).rsplit("; exec ", 1)[0]]
                    result = subprocess.run(
                        args,
                        cwd=Path(temp) if shell == "pwsh" else folder,
                        capture_output=True,
                        timeout=20,
                        check=False,  # the exit code is the thing under test
                    )
                    # sh returns the failure directly. The PowerShell test wrapper
                    # exits with LASTEXITCODE after the script catches the failure.
                    self.assertEqual(result.returncode, 7, result.stderr)
                    self.assertEqual(json.loads(output.read_text(encoding="utf-8")), values)
                    self.assertFalse(marker.exists())

    def test_separators_and_profile(self):
        tab = PlannedTab("title;", PurePosixPath("."), Path("folder;"), (("echo", "ok"),))
        plan = LaunchPlan("test", None, (tab,))
        self.assertIn("title\\;", l.wt_arguments(plan))
        self.assertNotIn("-NoProfile", l.wt_arguments(plan))
        args = l.tmux_arguments(plan, "test")
        self.assertIn("title\\;", args)
        self.assertIn("folder\\;", args)
        # Exercise tmux's separator rule for the shell-command argument too.
        with patch.object(l.shlex, "join", return_value="command;"):
            self.assertEqual(l.tmux_arguments(plan, "test")[-1], "command\\;")

    def test_tmux_messages(self):
        plan = LaunchPlan("test", None, ())
        for env, action in [({}, "attach-session"), ({"TMUX": "yes"}, "switch-client")]:
            with (
                patch.dict(l.os.environ, env, clear=True),
                patch.object(l, "select_launcher", return_value="tmux"),
                patch.object(l, "invoke", side_effect=[Mock(returncode=1), Mock(returncode=0)]),
            ):
                self.assertIn("tmux " + action, l.launch(plan, "test"))
