"""Isolated user defaults and T3 integration tests."""

import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from support import TempDirTestCase, init_repo, run_cli

from sk8r import defaults, t3settings
from sk8r.config import ConfigError, parse_config
from sk8r.journal import record, undo
from sk8r.presets import load_preset


class DefaultsTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.path = self.tmp / "defaults.toml"
        self.env = patch.dict(os.environ, {"SK8R_DEFAULTS": str(self.path)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def write(self, text):
        self.path.write_text("schema_version = 1\n" + text, encoding="utf-8")

    def test_show_names_the_defaults_file_and_marks_unset_values(self):
        with patch.dict(os.environ), patch.object(defaults, "defaults_path", return_value=self.path):
            del os.environ["SK8R_DEFAULTS"]
            code, text, err = run_cli("defaults")
            self.assertEqual(code, 0, err)
            self.assertEqual(text.splitlines()[0], f"Defaults file: {self.path}")
            self.assertIn("t3.project.model: not set", text.splitlines())
            self.assertIn("run.launcher: auto (built-in)", text.splitlines())
        self.assertIn(f"Defaults file: {self.path} (SK8R_DEFAULTS)", run_cli("defaults")[1])
        self.assertIn(f"Defaults file: {self.path} (--defaults)", run_cli("--defaults", str(self.path), "defaults")[1])
        data = json.loads(run_cli("defaults", "--json")[1])
        self.assertIsNone(data["t3.project.model"]["value"])
        self.assertEqual(data["path"], {"value": str(self.path), "source": "env"})

    def test_model_forms_and_errors(self):
        for value in ("claudeAgent/claude-opus-5-5", '{ instance = "claudeAgent", model = "claude-opus-5-5" }'):
            self.assertEqual(run_cli("defaults", "set", "t3.project.model", value)[0], 0)
            self.assertEqual(
                defaults.load()["t3.project.model"], {"instance": "claudeAgent", "model": "claude-opus-5-5"}
            )
        for field, value in (("instance", "other"), ("model", "vendor/model")):
            self.assertEqual(run_cli("defaults", "set", "t3.project.model." + field, value)[0], 0)
        self.assertEqual(defaults.load()["t3.project.model"], {"instance": "other", "model": "vendor/model"})
        self.assertEqual(run_cli("defaults", "set", "t3.project.model", "agent/vendor/model")[0], 0)
        self.assertEqual(defaults.load()["t3.project.model"]["model"], "vendor/model")
        for value in ("invalid", "/model", "agent/", "{}", '{ instance = 1, model = "m" }'):
            before = self.path.read_bytes()
            code, _, error = run_cli("defaults", "set", "t3.project.model", value)
            self.assertEqual(code, 1)
            self.assertIn("expected", error)
            self.assertIn("e.g.", error)
            self.assertEqual(self.path.read_bytes(), before)

    def test_template_roundtrip_and_section_spacing(self):
        for newline in ("\n", "\r\n"):
            original = defaults.template_text().replace("\n", newline).encode()
            self.path.write_bytes(original)
            for key, value, template in (
                (
                    "t3.project.model",
                    "agent/model",
                    '# model = { instance = "claudeAgent", model = "claude-opus-5-5" }',
                ),
                ("t3.project.thread_env_mode", "worktree", '# thread_env_mode = "local"'),
            ):
                self.assertEqual(run_cli("defaults", "set", key, value)[0], 0)
                rendered = (
                    'model = { instance = "agent", model = "model" }'
                    if key.endswith("model")
                    else 'thread_env_mode = "worktree"'
                )
                self.assertEqual(self.path.read_bytes(), original.replace(template.encode(), rendered.encode()))
                self.assertEqual(run_cli("defaults", "unset", key)[0], 0)
                self.assertEqual(self.path.read_bytes(), original)
            original = ("schema_version = 1\n[t3.project]\n# keep\n\n[env.defaults]\n").replace("\n", newline).encode()
            self.path.write_bytes(original)
            self.assertEqual(run_cli("defaults", "set", "t3.project.thread_env_mode", "worktree")[0], 0)
            expected = original.replace(
                ("# keep" + newline).encode(), ("# keep" + newline + 'thread_env_mode = "worktree"' + newline).encode()
            )
            self.assertEqual(self.path.read_bytes(), expected)
            self.assertEqual(run_cli("defaults", "unset", "t3.project.thread_env_mode")[0], 0)
            self.assertEqual(self.path.read_bytes(), original)

    def test_set_choices_union(self):
        for value in ("uv", "poetry", "venv", "plain"):
            self.assertEqual(run_cli("defaults", "set", "choices.python", value)[0], 0)
        before = self.path.read_bytes()
        for key, value in (("choices.python", "bogus"), ("choices.typo", "uv")):
            code, _, error = run_cli("defaults", "set", key, value)
            self.assertEqual(code, 1)
            self.assertIn("expected", error)
            self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(run_cli("defaults", "set", "choices.port", "8099")[0], 0)

    def test_locations_and_guard(self):
        from support import _original_defaults_path

        with patch.dict(os.environ, {"APPDATA": str(self.tmp), "XDG_CONFIG_HOME": str(self.tmp)}, clear=True):
            with patch.object(sys, "platform", "win32"):
                self.assertEqual(_original_defaults_path(), self.tmp / "sk8r" / "defaults.toml")
            with patch.object(sys, "platform", "linux"):
                self.assertEqual(_original_defaults_path(), self.tmp / "sk8r" / "defaults.toml")
            with patch.object(Path, "home", return_value=self.tmp), patch.object(sys, "platform", "darwin"):
                del os.environ["XDG_CONFIG_HOME"]
                self.assertEqual(_original_defaults_path(), self.tmp / ".config/sk8r/defaults.toml")
        with (
            patch.dict(os.environ, {"SK8R_DEFAULTS": str(Path.home() / ".config/sk8r/defaults.toml")}),
            self.assertRaisesRegex(AssertionError, "real user defaults"),
        ):
            defaults.load()

    def test_missing_and_strict_validation(self):
        self.assertEqual(defaults.load(), {})
        for text, location in [
            ("[run]\nwat = 1", "run.wat"),
            ('[t3]\nregister = "bad"', "t3.register"),
            ("[run]\ncheck_timeout = false", "run.check_timeout"),
            ('[t3.project]\nmodel = { model = "x" }', "t3.project.model"),
            ("[env.defaults]\nKEY = 42", "env.defaults.KEY"),
        ]:
            with self.subTest(text=text):
                self.write(text)
                with self.assertRaisesRegex(ValueError, location):
                    defaults.load()
                self.assertEqual(run_cli("defaults")[0], 1)
                root = init_repo(self.tmp / "invalid-repo")
                (root / "sk8r.toml").write_text('schema_version=1\n[project]\nname="test"\n', encoding="utf-8")
                code, _, error = run_cli("start", "dev", "--project", str(root))
                self.assertEqual(code, 1)
                self.assertIn(location, error)

    def test_edit_preserves_comments_crlf_and_atomic(self):
        original = b'schema_version = 1\r\n# hello\r\n[run]\r\nlauncher = "auto" # keep\r\ncheck_timeout = 20\r\n'
        self.path.write_bytes(original)
        self.assertEqual(run_cli("defaults", "set", "run.launcher", "tmux")[0], 0)
        self.assertEqual(self.path.read_bytes(), original.replace(b'"auto"', b'"tmux"'))
        before = self.path.read_bytes()
        with patch("sk8r.safewrite.os.replace", side_effect=OSError("failure")):
            self.assertEqual(run_cli("defaults", "set", "run.launcher", "print")[0], 1)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(run_cli("defaults", "unset", "run.launcher")[0], 0)
        self.assertNotIn(b"launcher =", self.path.read_bytes())
        self.assertIn(b"# hello\r\n", self.path.read_bytes())
        self.assertEqual(run_cli("defaults", "set", "t3.project.thread_env_mode", "local")[0], 0)
        self.assertEqual(defaults.load()["t3.project.thread_env_mode"], "local")
        self.assertEqual(run_cli("defaults", "set", "run.unknown", "x")[0], 1)

    def test_commands_init_show_path_override(self):
        self.assertEqual(run_cli("defaults", "path")[1].strip(), str(self.path))
        with patch("sys.stdin.isatty", return_value=False):
            self.assertEqual(run_cli("defaults", "init")[0], 1)
        self.assertFalse(self.path.exists())
        self.assertEqual(run_cli("defaults", "init", "--yes")[0], 0)
        self.assertEqual(defaults.load(), {})
        self.assertEqual(run_cli("defaults", "init", "--yes")[0], 1)
        self.assertEqual(run_cli("defaults", "set", "run.check_timeout", "12")[0], 0)
        shown = json.loads(run_cli("defaults", "--json")[1])
        self.assertEqual(shown["run.check_timeout"], {"value": 12, "source": "user file"})
        other = self.tmp / "other.toml"
        self.assertEqual(run_cli("--defaults", str(other), "defaults", "set", "run.launcher", "print")[0], 0)
        self.assertEqual(defaults.load(other)["run.launcher"], "print")

    def test_choices_precedence(self):
        self.write('[choices]\npython = "plain"\n')
        preset = load_preset("django")
        self.assertEqual(preset.identify(self.tmp)["python"]["source"], "user-default")
        self.assertIn("from your defaults", preset.preview(self.tmp))
        (self.tmp / "uv.lock").touch()
        self.assertEqual(preset.identify(self.tmp)["python"]["source"], "inferred")
        self.assertEqual(preset.identify(self.tmp, {"python": "plain"})["python"]["source"], "explicit")
        (self.tmp / "uv.lock").unlink()
        self.write('[choices]\npython = "invalid"\n')
        with self.assertRaises(ConfigError):
            preset.identify(self.tmp)

    def test_config_merging(self):
        self.write(
            '[run]\ncheck_timeout = 13\n[t3]\nregister = "off"\n[env.defaults]\nDEBUG = "user"\nEXTRA = "local"\n'
        )
        data = {
            "schema_version": 1,
            "project": {"name": "sample"},
            "run": {
                "dev": {"env": {"defaults": {"DEBUG": "profile"}}, "tabs": [{"title": "app", "commands": [["python"]]}]}
            },
        }
        config = parse_config(data, source=self.tmp / "sk8r.toml")
        self.assertEqual(config.t3_register, "off")
        self.assertEqual(config.run["dev"].tabs[0].check_timeout, 13)
        assert config.run["dev"].env is not None
        self.assertEqual(config.run["dev"].env["defaults"], {"DEBUG": "profile", "EXTRA": "local"})
        data["t3"] = {"register": "file"}
        data["run"]["dev"]["tabs"][0]["check_timeout"] = 7
        config = parse_config(data, source=self.tmp / "sk8r.toml")
        self.assertEqual(config.t3_register, "file")
        self.assertEqual(config.run["dev"].tabs[0].check_timeout, 7)

    def test_t3_path_precedence(self):
        self.write('[t3]\nsettings = "~/fake-settings.json"\n')
        with (
            patch.dict(os.environ, {"SK8R_DEFAULTS": str(self.path)}),
            patch.dict(os.environ, {"USERPROFILE": str(self.tmp), "HOME": str(self.tmp)}),
        ):
            os.environ.pop("SK8R_T3_SETTINGS", None)  # support.py points every test at a scratch file
            self.assertEqual(t3settings.settings_path(), (self.tmp / "fake-settings.json").absolute())
        with patch.dict(os.environ, {"SK8R_T3_SETTINGS": str(self.tmp / "env.json")}):
            self.assertEqual(t3settings.settings_path(), self.tmp / "env.json")
            self.assertEqual(t3settings.settings_path(self.tmp / "flag.json"), self.tmp / "flag.json")

    def test_t3_atomic_backup_keep_override_and_exact_undo(self):
        root = init_repo(self.tmp / "repo")
        path = self.tmp / "settings.json"
        original = b'{"projectSettingsOverrides":{"p":{"defaultThreadEnvMode":"worktree"}}, "foreign": 2}\r\n'
        path.write_bytes(original)
        desired = {
            "defaultThreadEnvMode": "local",
            "defaultModelSelection": {"instanceId": "claudeAgent", "model": "claude-opus-5-5"},
        }
        scripts = [{"id": "sk8r-dev-app", "command": "sk8r start dev --tab app --here"}]
        old, new = t3settings.plan(path, "p", scripts, desired)
        self.assertEqual(json.loads(new)["projectSettingsOverrides"]["p"]["defaultThreadEnvMode"], "worktree")
        old, new = t3settings.plan(path, "p", scripts, desired, True)
        with patch("sk8r.t3settings.replace_file", wraps=t3settings.replace_file) as replace:
            backup = t3settings.write(path, old, new)
            self.assertEqual(replace.call_count, 1)
        assert backup is not None
        self.assertEqual(Path(backup).read_bytes(), original)
        record(root, path, "t3-entries", old, new, project="p", scripts=scripts)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(undo(root, yes=True, t3_settings=path), 0)
        self.assertEqual(path.read_bytes(), original)

    def test_run_json_sources_and_registration_override(self):
        root = init_repo(self.tmp / "repo")
        self.write('[choices]\nport = "8099"\n[t3]\nregister = "off"\n')
        code, out, err = run_cli("run", "--project", str(root), "--preset", "python-server", "--dry-run", "--json")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(data["identified"]["choices"]["port"]["source"], "user-default")
        self.assertEqual(data["t3_mode"], "off")
        code, out, err = run_cli(
            "run",
            "--project",
            str(root),
            "--preset",
            "python-server",
            "--dry-run",
            "--json",
            "--t3",
            "file",
            "--set",
            "port=8098",
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["t3_mode"], "file")
        self.assertEqual(json.loads(out)["identified"]["choices"]["port"]["source"], "explicit")

    def test_launcher_precedence(self):
        root = init_repo(self.tmp / "repo")
        (root / "sk8r.toml").write_text(
            'schema_version=1\n[project]\nname="test"\n[[run.dev.tabs]]\ntitle="app"\ncommands=[["python"]]\n',
            encoding="utf-8",
        )
        self.write('[run]\nlauncher = "print"\n')
        with patch("sk8r.launchers.launch", return_value="launched") as launch:
            self.assertEqual(run_cli("start", "dev", "--no-check", "--project", str(root))[0], 0)
            self.assertEqual(launch.call_args.args[2], "print")
            self.assertEqual(run_cli("start", "dev", "--no-check", "--project", str(root), "--launcher", "tmux")[0], 0)
            self.assertEqual(launch.call_args.args[2], "tmux")

    def test_env_never_overwrites_and_names_only(self):
        from sk8r.appenv import apply

        root = init_repo(self.tmp / "repo")
        self.write('[env.defaults]\nEXTRA = "private-value"\nDEBUG = "private-debug"\n')
        config = parse_config(
            {
                "schema_version": 1,
                "project": {"name": "test"},
                "run": {"dev": {"env": {}, "tabs": [{"title": "app", "commands": [["python"]]}]}},
            },
            source=root / "sk8r.toml",
        )
        (root / ".env").write_bytes(b"DEBUG=keep-me\n")
        env = config.run["dev"].env
        assert env is not None
        with redirect_stdout(io.StringIO()) as out:
            apply(root, env)
        self.assertEqual(out.getvalue(), "added EXTRA to .env\n")
        self.assertIn(b"DEBUG=keep-me", (root / ".env").read_bytes())
        self.assertIn(b'EXTRA="private-value"', (root / ".env").read_bytes())
        shown = run_cli("defaults", "--json")[1]
        self.assertIn("EXTRA", shown)
        self.assertNotIn("private-value", shown)

    def test_run_t3_defaults_text_plan_and_write(self):
        root = init_repo(self.tmp / "repo")
        subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "--allow-empty",
                "-m",
                "test fixture",
            ],
            capture_output=True,
            check=True,
        )
        (root / "sk8r.toml").write_text(
            'schema_version=1\n[project]\nname="test"\n[[run.dev.tabs]]\ntitle="app"\ncommands=[["python"]]\n',
            encoding="utf-8",
        )
        self.write(
            '[t3.project]\nmodel = { instance = "claudeAgent", model = "claude-opus-5-5" }\nthread_env_mode = "local"\n'
        )
        path = self.tmp / "settings.json"
        path.write_bytes(b'{"foreign": 1}\r\n')
        argv = [
            "run",
            "--project",
            str(root),
            "--t3-project",
            "p",
            "--t3-settings",
            str(path),
            "--t3",
            "settings",
            "--no-setup",
            "--no-env",
            "--no-verify",
        ]
        code, out, err = run_cli(*argv, "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertIn("Your T3 project defaults (model, threads) are not written; add --t3-defaults", out)
        self.assertNotIn("Set T3 project defaults", out)
        argv.append("--t3-defaults")
        code, out, err = run_cli(*argv, "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertIn("Set T3 project defaults: model claude-opus-5-5 (claudeAgent)", out)
        with patch("sk8r.t3settings.replace_file", wraps=t3settings.replace_file) as replace:
            code, _, err = run_cli(*argv, "--yes")
            self.assertEqual(code, 0, err)
            self.assertEqual(replace.call_count, 1)
        self.assertEqual(
            json.loads(path.read_bytes())["projectSettingsOverrides"]["p"]["defaultThreadEnvMode"], "local"
        )
        with redirect_stdout(io.StringIO()):
            self.assertEqual(undo(root, yes=True, t3_settings=path), 0)
        self.assertEqual(path.read_bytes(), b'{"foreign": 1}\r\n')
