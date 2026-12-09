import json
import subprocess
import sys
from unittest.mock import patch

from support import TempDirTestCase, init_repo, run_cli

from sk8r.config import ConfigError, load_config
from sk8r.doctor import Report, diagnose
from sk8r.start import build_plan, run_here, select_tab
from sk8r.t3 import build_scripts, merge_scripts


class RegistrationTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        (self.root / "work").mkdir()
        self.target = self.root / "sk8r.toml"
        self.write()

    def write(self, commands=None, title="App Server", extra=""):
        commands = commands or [[sys.executable, "-c", "pass"]]
        self.target.write_text(
            'schema_version=1\n[project]\nname="test"\n'
            "[run.dev]\nsetup_on_worktree=true\n[[run.dev.tabs]]\n"
            f'title={json.dumps(title)}\ndir="work"\ncommands={json.dumps(commands)}\n'
            'preview_url="https://example.test"\n' + extra,
            encoding="utf-8",
        )

    def cli(self, *args):
        return run_cli("run", "--no-setup", "--no-env", "--no-verify", "--project", str(self.root), *args)

    def test_run_preview_flags_the_powershell_preset_installs_in_text_and_json(self):
        self.target.unlink()
        (self.root / "App.ps1").touch()
        (self.root / "RequiredResources.psd1").touch()
        args = ("run", "--preset", "powershell-gui", "--dry-run", "--t3", "off", "--project", str(self.root))
        note = "Installs PowerShell modules for your user account. sk8r undo leaves them installed."
        with patch("sk8r.run.diagnose", return_value=Report(())):
            code, out, err = run_cli(*args)
            self.assertEqual((code, err), (0, ""))
            lines = out.splitlines()
            note_indexes = [i for i, line in enumerate(lines) if line.strip() == note]
            self.assertEqual(len(note_indexes), 2)
            for index in note_indexes:
                self.assertIn("Install-PSResource", lines[index - 1])
                self.assertIn("-Scope CurrentUser", lines[index - 1])
            code, out, err = run_cli(*args, "--json")
            self.assertEqual(code, 0, err)
        entries = [item for item in json.loads(out)["plan"] if item["action"] == "setup"]
        self.assertEqual([item["profile"] for item in entries], ["dev", "check"])
        for item in entries:
            self.assertEqual(item["command_notes"], {"0": note})
            self.assertIn("-Scope", item["commands"][0])
        self.assertFalse(self.target.exists())

    def test_here_order_failure_cwd_and_refs(self):
        self.write(
            [
                [sys.executable, "-c", "from pathlib import Path; Path('marker').write_text('first')"],
                [sys.executable, "-c", "raise SystemExit(7)"],
                [sys.executable, "-c", "from pathlib import Path; Path('late').touch()"],
            ]
        )
        for ref in ("App Server", "1"):
            code, _, err = run_cli("start", "dev", "--tab", ref, "--here", "--no-check", "--project", str(self.root))
            self.assertEqual(code, 7, err)
        self.assertEqual((self.root / "work/marker").read_text(), "first")
        self.assertFalse((self.root / "work/late").exists())
        self.assertEqual(run_cli("start", "dev", "--here")[0], 2)

    def test_here_interrupt_and_doctor_block(self):
        config = load_config(self.root)
        with patch("subprocess.run", side_effect=KeyboardInterrupt):
            self.assertEqual(run_here(config, select_tab(build_plan(config, "dev"), "1")), 130)
        self.write([["not-a-real-program-sk8r"]])
        self.assertEqual(run_cli("start", "dev", "--tab", "1", "--here", "--project", str(self.root))[0], 1)

    def test_scripts_variants_setup_preview_collisions(self):
        self.write(
            extra='[run.dev.variants.fast]\nreplace={"App Server"=[["git"]]}\n'
            '[[run.dev.setup]]\ndescription="install"\ncommands=[["git","--version"]]\n'
        )
        scripts = build_scripts(load_config(self.root), trusted=True)
        self.assertEqual(len(scripts), 3)
        self.assertEqual(scripts[0]["id"], "sk8r-dev-app-server")
        self.assertIn("--tab 1 --here", scripts[0]["command"])
        self.assertEqual(scripts[0]["previewUrl"], "https://example.test")
        self.assertIn("dev fast", scripts[1]["command"])
        self.assertTrue(scripts[2]["runOnWorktreeCreate"])
        self.assertFalse(scripts[0]["runOnWorktreeCreate"])
        self.assertNotIn("stopOnSettle", scripts[0])
        self.write(
            title="setup",
            extra='[[run.dev.setup]]\ndescription="install"\ncommands=[["git"]]\n'
            '[[run.dev.tabs]]\ntitle="SETUP"\ncommands=[["git"]]\n',
        )
        scripts = build_scripts(load_config(self.root), trusted=True)
        self.assertEqual(len({s["id"] for s in scripts}), len(scripts))
        self.assertEqual(scripts, build_scripts(load_config(self.root), trusted=True))

    def test_schema_rejects_invalid_fields(self):
        for old, new in [
            ("https://example.test", "ftp://example.test"),
            ("setup_on_worktree=true", "setup_on_worktree=1"),
            ("[project]", '[t3]\nregister="bad"\n[project]'),
        ]:
            self.write()
            self.target.write_text(self.target.read_text().replace(old, new), encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(self.root)

    def test_confirmation_and_file_preservation(self):
        original = self.target.read_bytes()
        path = self.root / "t3.json"
        other = {"id": "manual", "command": "echo hi"}
        path.write_bytes(
            json.dumps({"other": {"a": 1}, "scripts": [other, {"id": "sk8r-old"}]}, indent=4)
            .replace("\n", "\r\n")
            .encode()
        )
        with patch("sk8r.run.diagnose", return_value=Report(())):
            with patch("sys.stdin.isatty", return_value=False):
                self.assertEqual(self.cli()[0], 1)
            for answer, expected in [("no", 1), ("yes", 0)]:
                with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value=answer):
                    self.assertEqual(self.cli()[0], expected)
            data = json.loads(path.read_text())
            self.assertEqual(data["other"], {"a": 1})
            self.assertEqual(data["scripts"][0], other)
            before = path.read_bytes()
            self.assertEqual(self.cli("--yes")[0], 0)
            self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.target.read_bytes(), original)

    def test_json_dry_run_modes_and_existing_usage(self):
        with patch("sk8r.run.diagnose", return_value=Report(())):
            for mode in ("both", "file", "tool", "off"):
                code, out, _ = self.cli("--dry-run", "--json", "--t3", mode)
                self.assertEqual(code, 0)
                data = json.loads(out)
                self.assertEqual(data["t3_mode"], mode)
                self.assertTrue(data["ready"])
                self.assertEqual(data["t3_import_needed"], mode in ("file", "both"))
            self.assertFalse((self.root / "t3.json").exists())
        self.assertEqual(self.cli("--preset", "python-server")[0], 2)
        self.assertIn("launching moved", run_cli("run", "--no-setup", "--no-env", "--no-verify", "dev")[2])

    def test_pack_hint_only_without_a_context_pack(self):
        hint = "Optional: sk8r pack init adopts the context pack"
        with patch("sk8r.run.diagnose", return_value=Report(())):
            self.assertIn(hint, self.cli("--dry-run")[1])
            (self.root / "docs").mkdir()
            (self.root / "docs" / "context-pack.md").write_text("# Pack" + chr(10), encoding="utf-8")
            self.assertNotIn(hint, self.cli("--dry-run")[1])  # G6

    def test_import_hint_and_json_written_unchanged_tool_only(self):
        from sk8r.run import NO_PROJECT_HINT as hint

        with patch("sk8r.run.diagnose", return_value=Report(())):
            code, out, err = self.cli("--dry-run")
            self.assertEqual((code, err), (0, ""))
            self.assertIn(hint, out.splitlines())
            self.assertIn('"t3_mode": "file"', self.cli("--dry-run", "--json")[1])
            code, out, err = self.cli("--yes", "--json")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["t3_file"]["status"], "written")
            self.assertIs(json.loads(out)["t3_import_needed"], True)
            self.assertIn(hint, err.splitlines())
            code, out, err = self.cli("--yes", "--json")
            self.assertEqual(code, 0)
            self.assertIs(json.loads(out)["t3_import_needed"], False)
            self.assertNotIn(hint, err)
            (self.root / "t3.json").unlink()
            code, out, err = self.cli("--t3", "tool", "--json")
            self.assertEqual(code, 0)
            self.assertIs(json.loads(out)["t3_import_needed"], False)
            self.assertNotIn(hint, err)
            self.assertFalse((self.root / "t3.json").exists())

    def test_identify_none_one_several_and_overrides(self):
        self.target.unlink()
        code, out, _ = self.cli("--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("No preset matches this repository.", out)
        self.assertIn("`sk8r presets list`", out)
        self.assertIn("`sk8r pack init --dry-run`", out)
        self.assertIn("custom profile in sk8r.toml", out)
        self.assertIn("docs/run.md#custom-profiles", out)
        self.assertFalse(self.target.exists())
        (self.root / "package.json").write_text("{}", encoding="utf-8")
        code, out, _ = self.cli("--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("No preset fully matches", out)
        self.assertIn("`sk8r pack init --dry-run`", out)
        self.assertIn("custom profile in sk8r.toml", out)
        (self.root / "package.json").unlink()
        with patch("sk8r.run.diagnose", return_value=Report(())):
            code, out, _ = self.cli("--preset", "python-server", "--set", "python=plain", "--dry-run", "--json")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["identified"]["preset"], "python-server")
            self.assertFalse(self.target.exists())
            (self.root / "index.html").write_text("hello", encoding="utf-8")
            self.assertEqual(self.cli("--dry-run")[0], 0)
            (self.root / "package.json").write_text("{}", encoding="utf-8")
            code, out, _ = self.cli("--dry-run")
            self.assertEqual(code, 0)
            self.assertIn("partial: missing next.config.*", out)
            (self.root / "next.config.js").touch()
            code, out, _ = self.cli("--dry-run")
            self.assertEqual(code, 1)
            self.assertIn("Candidates: ", out)
            self.assertIn("python-server", out)
            self.assertIn("node-next", out)
            self.assertEqual(self.cli("--preset", "python-server", "--set", "python=plain", "--yes")[0], 0)
            self.assertTrue(self.target.exists())

    def test_register_on_master_without_context_records(self):
        self.target.unlink()
        subprocess.run(["git", "-C", str(self.root), "symbolic-ref", "HEAD", "refs/heads/master"], check=True)
        subprocess.run(
            [
                "git",
                "-C",
                str(self.root),
                "-c",
                "user.name=Test",
                "-c",
                "user.email=t@example.test",
                "commit",
                "--allow-empty",
                "-qm",
                "initial",
            ],
            check=True,
        )
        (self.root / "site").mkdir()
        self.assertFalse((self.root / "TODO.md").exists())
        self.assertFalse((self.root / "docs/context-pack.md").exists())
        code, out, err = self.cli("--preset", "python-server", "--set", "dir=site", "--yes")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(self.target.exists())
        self.assertTrue((self.root / "t3.json").exists())
        code, out, err = run_cli("doctor", "--project", str(self.root), "--json")
        self.assertEqual(code, 0, err)
        self.assertNotIn("records-branch-missing", [f["code"] for f in json.loads(out)["findings"]])

    def test_piped_plan_precedes_child_output(self):
        self.write(
            [[sys.executable, "-c", "print('CHILD OUTPUT')"]],
            extra='[[run.dev.setup]]\ndescription="install"\ncommands='
            + json.dumps([[sys.executable, "-c", "print('CHILD OUTPUT')"]])
            + "\n",
        )
        # A separate process sees real trust checks: approve the commands first, as a user would.
        approval = subprocess.run(
            [sys.executable, "-m", "sk8r", "trust", "--yes", "--project", str(self.root)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(approval.returncode, 0, approval.stderr)
        for args, marker in [
            (["start", "dev", "--tab", "1", "--here", "--no-check"], "profile: dev"),
            (["setup", "dev", "--yes"], "setup profile: dev"),
        ]:
            result = subprocess.run(
                [sys.executable, "-m", "sk8r", *args, "--project", str(self.root)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertLess(result.stdout.index(marker), result.stdout.index("\nCHILD OUTPUT"))

    def test_merge_order(self):
        a, b = {"name": "manual", "command": "echo hi"}, {"id": "b"}
        self.assertEqual(
            merge_scripts({"scripts": [a, {"id": "sk8r-old"}, b]}, [{"id": "sk8r-new"}])["scripts"],
            [a, {"id": "sk8r-new"}, b],
        )

    def test_doctor_file_findings(self):
        subprocess.run(
            [
                "git",
                "-C",
                str(self.root),
                "-c",
                "user.name=Test",
                "-c",
                "user.email=t@example.test",
                "commit",
                "--allow-empty",
                "-qm",
                "initial",
            ],
            check=True,
        )
        path = self.root / "t3.json"
        self.assertNotIn("t3-file-stale", [f.code for f in diagnose(self.root).findings])
        path.write_text("{", encoding="utf-8")
        self.assertIn("t3-file-invalid", [f.code for f in diagnose(self.root).findings])
        path.write_text('{"scripts":[]}', encoding="utf-8")
        finding = next(f for f in diagnose(self.root).findings if f.code == "t3-file-stale")
        self.assertEqual(finding.fix.command, ("sk8r", "run", "--t3", "file"))

    def test_init_append_preserves_existing_and_refuses_without_tty(self):
        original = b'schema_version=1\r\n[project]\r\nname="kept"'
        self.target.write_bytes(original)
        with patch("sk8r.run.diagnose", return_value=Report(())):
            with patch("sys.stdin.isatty", return_value=False):
                self.assertEqual(self.cli("--preset", "python-server")[0], 1)
                self.assertEqual(self.target.read_bytes(), original)
            self.assertEqual(self.cli("--preset", "python-server", "--yes", "--t3", "off")[0], 0)
        self.assertTrue(self.target.read_bytes().startswith(original))
        self.assertEqual(load_config(self.root).project.name, "kept")

    def test_atomic_replace_failure_leaves_file(self):
        path = self.root / "t3.json"
        original = b'{"scripts":[{"id":"manual"}]}'
        path.write_bytes(original)
        with patch("sk8r.run.diagnose", return_value=Report(())), patch("os.replace", side_effect=OSError("denied")):
            code, out, _ = self.cli("--yes", "--json")
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ready"])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(self.root.glob(".t3.json.*.tmp")), [])

    def test_tool_stale_and_invalid_still_emit_built_scripts(self):
        path = self.root / "t3.json"
        with patch("sk8r.run.diagnose", return_value=Report(())):
            for text in ('{"scripts":[]}', "{"):
                path.write_text(text, encoding="utf-8")
                code, out, err = self.cli("--t3", "tool", "--json")
                self.assertEqual(code, 0)
                self.assertTrue(json.loads(out)["scripts"])
                self.assertIn("t3.json", err)
                self.assertEqual(path.read_text(encoding="utf-8"), text)

    def test_batch_arguments_refused_and_safe_program_resolved(self):
        from pathlib import Path

        self.write([["shim", "%PATH%"]])
        config = load_config(self.root)
        with patch("sk8r.doctor.resolve_program", return_value=Path("shim.cmd")), patch("subprocess.run") as run:
            with self.assertRaisesRegex(ValueError, "batch program"):
                run_here(config, build_plan(config, "dev").tabs[0])
            run.assert_not_called()

    def test_slug_collisions_stable_when_tabs_reordered(self):
        from dataclasses import replace

        self.write(title="A B", extra='[[run.dev.tabs]]\ntitle="A-B"\ncommands=[["git"]]\n')
        config = load_config(self.root)
        first = {s["name"]: s["id"] for s in build_scripts(config)}
        profile = config.run["dev"]
        reordered = replace(config, run={"dev": replace(profile, tabs=tuple(reversed(profile.tabs)))})
        self.assertEqual(first, {s["name"]: s["id"] for s in build_scripts(reordered)})
