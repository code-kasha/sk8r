import json
import socket
import subprocess
import sys
from unittest.mock import patch

from support import TempDirTestCase, init_repo, run_cli

from sk8r.config import ConfigError, load_config
from sk8r.presets import load_preset
from sk8r.t3 import build_scripts
from sk8r.verify import listening, stop, verify_tab

TINY_SERVER = """
import http.server, socketserver, sys
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(404)
        self.end_headers()
    def log_message(self, *args):
        pass
socketserver.TCPServer.allow_reuse_address = True
socketserver.TCPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
"""


class VerifyTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        subprocess.run(
            [
                "git",
                "-C",
                str(self.root),
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.com",
                "commit",
                "--allow-empty",
                "-qm",
                "fixture",
            ],
            check=True,
        )
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}/missing"
        # A minimal server: http.server.HTTPServer calls socket.getfqdn() before listening, which can
        # stall for a long time on macOS CI runners; socketserver.TCPServer does not.
        self.server = [sys.executable, "-u", "-c", TINY_SERVER, str(self.port)]
        self.write()

    def write(self, commands=None, url=True, extra="", timeout: float | str = 30):
        # Generous: a cold Python start on CI macOS runners can take several seconds. Tests that
        # expect a timeout pass their own short value; answering servers finish immediately.
        self.target = self.root / "sk8r.toml"
        self.target.write_text(
            'schema_version=1\n[project]\nname="test"\n[run.dev]\n'
            '[[run.dev.tabs]]\ntitle="backend"\ncommands='
            + json.dumps(commands or [self.server])
            + "\n"
            + (f"check_url={json.dumps(self.url)}\n" if url else "")
            + f"check_timeout={timeout}\n"
            + extra,
            encoding="utf-8",
        )

    def verify(self):
        result = verify_tab(load_config(self.root), "dev", None, "backend")
        self.assertTrue(result["port_free"])
        self.assertFalse(listening("127.0.0.1", self.port))
        self.assertFalse((self.root / ".git/sk8r/journal.json").exists())
        return result

    def test_loopback_config_and_unvalidated_defence(self):
        from dataclasses import replace

        for host in ("localhost", "LOCALHOST.", "127.0.0.1", "127.5.6.7", "[::1]"):
            for port in ("", ":8765"):
                self.url = "http://" + host + port
                self.write()
                load_config(self.root)
        for host in (
            "example.com",
            "10.0.0.1",
            "0.0.0.0",
            "[::2]",
            "192.168.1.1",
            "localhost.evil.test",
            "user@localhost",
            "@localhost",
        ):
            self.url = "http://" + host
            self.write()
            with self.assertRaises(ConfigError):
                load_config(self.root)
        self.write(url=False, extra='preview_url="https://example.com"\n')
        config = load_config(self.root)
        scripts = build_scripts(config)
        self.assertEqual(len(scripts), 1)
        self.assertEqual(scripts[0]["previewUrl"], "https://example.com")
        code, out, _ = run_cli("run", "--dry-run", "--json", "--project", str(self.root))
        self.assertEqual(code, 0)
        self.assertNotIn('"action": "verify"', out)
        for explicit in (False, True):
            if explicit:
                profile = config.run["dev"]
                config = replace(
                    config, run={"dev": replace(profile, tabs=(replace(profile.tabs[0], check_url="http://10.0.0.1"),))}
                )
            with (
                patch("sk8r.verify.socket.create_connection") as socket_call,
                patch("sk8r.verify.build_opener") as opener,
            ):
                result = verify_tab(config, "dev", None, "backend")
            self.assertIn("not on this machine", result["reason"])
            socket_call.assert_not_called()
            opener.assert_not_called()

    def test_loopback_preview_fallback(self):
        self.write(url=False, extra=f"preview_url={json.dumps(self.url)}\n")
        self.assertTrue(self.verify()["launched"])

    def test_all_preset_checks_are_loopback(self):
        from sk8r.config import is_loopback_url
        from sk8r.presets import load_presets

        for preset in load_presets():
            for profile in preset.render().values():
                for tab in profile["tabs"]:
                    if tab.get("check_url"):
                        self.assertTrue(is_loopback_url(tab["check_url"]), preset.name)

    def test_http_error_is_answer_and_tree_stopped(self):
        # A grandchild server exercises process-tree cleanup on both OS families.
        code = "import subprocess,time; subprocess.Popen(" + repr(self.server) + "); time.sleep(60)"
        self.write([[sys.executable, "-u", "-c", code]])
        result = self.verify()
        self.assertTrue(result["launched"])
        self.assertEqual(result["status"], 404)

    def test_exit_log_and_json_secrecy(self):
        self.write([[sys.executable, "-u", "-c", "print('fake-secret'); raise SystemExit(3)"]])
        code, out, err = run_cli("verify", "dev", "--tab", "backend", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("not launched", out)
        self.assertIn("fake-secret", err)
        code, out, err = run_cli("verify", "dev", "--tab", "backend", "--project", str(self.root), "--json")
        self.assertEqual(code, 1)
        self.assertNotIn("fake-secret", out + err)
        self.assertIsNotNone(json.loads(out)["log_path"])

    def test_timeout(self):
        self.write(
            [
                [
                    sys.executable,
                    "-c",
                    f"import socket,time; s=socket.socket(); s.bind(('127.0.0.1', {self.port})); s.listen(); time.sleep(60)",
                ]
            ],
            timeout=0.8,
        )
        self.assertIn("timeout", self.verify()["reason"])

    def test_port_in_use_refuses(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", self.port))
            sock.listen()
            with patch("sk8r.verify.subprocess.Popen", side_effect=AssertionError("launched")):
                result = verify_tab(load_config(self.root), "dev", None, "backend")
            self.assertIn("port in use", result["reason"])
            self.assertIsNone(result["log_path"])

    def test_no_url_and_block(self):
        self.write(url=False)
        self.assertIn("cannot verify", self.verify()["reason"])
        self.write([["sk8r-does-not-exist"]])
        self.assertIn("blocked", self.verify()["reason"])

    def test_schema_and_buttons(self):
        scripts = build_scripts(load_config(self.root))
        self.assertEqual(scripts[1]["id"], "sk8r-dev-backend-check")
        self.assertEqual(scripts[1]["icon"], "test")
        for timeout in ("0", "-1", "true", '"bad"', "nan"):
            self.write(timeout=timeout)
            with self.assertRaises(ConfigError):
                load_config(self.root)

    def test_preset_urls(self):
        for name in ("django", "django-vite", "django-expo"):
            preset = load_preset(name)
            profile = preset.render({"port": "9123"})["dev"]
            self.assertEqual(profile["tabs"][0]["check_url"], "http://127.0.0.1:9123/admin/login/")
            if name != "django":
                self.assertTrue(profile["variants"])
        for name in ("django-vite", "fastapi-vite"):
            profile = load_preset(name).render()["dev"]
            self.assertEqual(profile["tabs"][1]["check_url"], "http://127.0.0.1:5173/")

    def test_python_server_run_checks_http_and_frees_port(self):
        self.target.unlink()
        site = self.root / "site"
        site.mkdir()
        (site / "index.html").write_text("<h1>Example</h1>", encoding="utf-8")
        code, out, err = run_cli(
            "run",
            "--project",
            str(self.root),
            "--preset",
            "python-server",
            "--set",
            "dir=site",
            "--set",
            f"port={self.port}",
            "--t3",
            "off",
            "--yes",
            "--json",
        )
        self.assertEqual(code, 0, err or out)
        (result,) = json.loads(out)["verify"]
        self.assertEqual(result["url"], f"http://127.0.0.1:{self.port}/")
        self.assertEqual(result["status"], 200)
        self.assertTrue(result["launched"])
        self.assertTrue(result["port_free"])
        self.assertFalse(listening("127.0.0.1", self.port))

    def run_flow(self, *flags):
        code, out, err = run_cli(
            "run",
            "--project",
            str(self.root),
            "--yes",
            "--json",
            "--t3-project",
            "fake-project",
            "--t3-settings",
            str(self.tmp / "settings.json"),
            "--t3",
            "both",
            *flags,
        )
        return code, json.loads(out), err

    def setup_flow(self, fail=False):
        command = [
            sys.executable,
            "-c",
            "from pathlib import Path; assert Path('t3.json').exists(); Path('installed').touch()"
            + ("; raise SystemExit(1)" if fail else ""),
        ]
        self.write(
            extra='[[run.dev.setup]]\ndescription="tiny setup"\ncommands=' + json.dumps([command]) + "\n"
            '[run.dev.env]\nrequired=["FAKE_KEY"]\n[run.dev.env.defaults]\nFAKE_KEY="fake-value"\n'
        )

    def test_full_order_states_and_single_confirmation(self):
        self.setup_flow()
        code, data, err = self.run_flow()
        self.assertEqual(code, 0, err)
        self.assertEqual([a["action"] for a in data["plan"]], ["t3.json", "T3 settings", "setup", "env", "verify"])
        self.assertEqual(data["verify"][0]["status"], 404)
        self.assertTrue(data["states"]["dev"]["dependencies installed"]["value"])
        self.assertTrue(data["states"]["dev"]["launched"]["backend"]["value"])
        self.assertNotIn("fake-value", err)
        self.assertTrue((self.root / ".env").exists())
        with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value="yes") as ask:
            code, _, err = run_cli("run", "--project", str(self.root), "--no-verify", "--t3", "off")
        self.assertEqual(code, 0, err)
        ask.assert_called_once()

    def test_flags_and_dry_run(self):
        self.setup_flow()

        def files():
            # Git may run background maintenance in .git; only the working tree matters here.
            return sorted(
                p.relative_to(self.root) for p in self.root.rglob("*") if ".git" not in p.relative_to(self.root).parts
            )

        before = files()
        code, data, err = self.run_flow("--dry-run")
        self.assertEqual(code, 0, err)
        self.assertEqual(before, files())
        self.assertFalse((self.tmp / "settings.json").exists())
        code, data, err = self.run_flow("--no-setup", "--no-env", "--no-verify")
        self.assertEqual(code, 0, err)
        self.assertFalse((self.root / "installed").exists())
        self.assertFalse((self.root / ".env").exists())
        self.assertFalse(data["verify"])
        self.assertEqual([a["action"] for a in data["plan"]], ["t3.json", "T3 settings"])

    def test_setup_failure_stops_verify(self):
        self.setup_flow(fail=True)
        with patch("sk8r.verify.verify_tab", side_effect=AssertionError("must not launch")):
            code, data, _ = self.run_flow()
        self.assertEqual(code, 1)
        self.assertFalse(data["verify"])
        self.assertEqual(data["states"]["dev"]["launched"]["backend"]["reason"], "setup failed")

    def test_independent_flags(self):
        self.setup_flow()
        code, data, err = self.run_flow("--no-env", "--no-verify")
        self.assertEqual(code, 0, err)
        self.assertTrue((self.root / "installed").exists())
        self.assertFalse((self.root / ".env").exists())
        self.assertNotIn("env", [a["action"] for a in data["plan"]])
        code, data, err = self.run_flow("--no-setup", "--no-verify")
        self.assertEqual(code, 0, err)
        self.assertTrue((self.root / ".env").exists())
        self.assertNotIn("setup", [a["action"] for a in data["plan"]])

    def test_preview_fallback_and_variant(self):
        self.write(extra="[run.dev.variants.lan]\nreplace={backend=" + json.dumps([self.server]) + "}\n")
        self.target.write_text(self.target.read_text().replace("check_url=", "preview_url="), encoding="utf-8")
        result = verify_tab(load_config(self.root), "dev", "lan", "1")
        self.assertTrue(result["launched"])
        self.assertTrue(result["port_free"])

    def test_new_config_full_flow(self):
        from sk8r.init import InitPlan

        self.setup_flow()
        raw = self.target.read_bytes()
        self.target.unlink()
        # Keep real preset selection but substitute a network-free generated plan.
        with patch("sk8r.run.plan_init", return_value=InitPlan(self.target, True, ("dev",), raw.decode(), None, raw)):
            code, data, err = self.run_flow("--preset", "django")
        self.assertEqual(code, 0, err)
        self.assertEqual(
            [a["action"] for a in data["plan"]], ["configuration", "t3.json", "T3 settings", "setup", "env", "verify"]
        )

    def test_human_plan_and_states_without_json(self):
        self.setup_flow()
        code, out, err = run_cli(
            "run",
            "--project",
            str(self.root),
            "--dry-run",
            "--t3",
            "both",
            "--t3-project",
            "fake-project",
            "--t3-settings",
            str(self.tmp / "settings.json"),
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("Whole plan:\n1. Update t3.json (3 buttons)"), out)
        self.assertIn("2. Write 3 buttons into T3 settings for project fake-project (backup first)", out)
        self.assertIn("3. Setup dev in", out)
        self.assertIn("4. Add app settings for dev to .env: FAKE_KEY (names only)", out)
        self.assertIn("5. Start check: dev/backend →", out)
        self.assertIn("Profile | State | Yes/No | Reason", out)
        for state in ("configured", "dependencies installed", "dry-run verified", "launched (backend)"):
            self.assertIn("dev | " + state + " |", out)
        self.assertIn("no | blocked until setup: env-missing", out)
        self.assertNotIn("  ok [", out)
        self.assertNotIn('"action":', out)
        self.assertNotIn('"value":', out)
        self.assertNotIn('"scripts":', out)
        self.assertNotIn("fake-value", out)

    def test_human_inferred_config_and_setup_block_codes(self):
        self.target.unlink()
        (self.root / "manage.py").touch()
        (self.root / "requirements.txt").touch()
        code, out, err = run_cli("run", "--project", str(self.root), "--preset", "django", "--dry-run", "--t3", "off")
        self.assertEqual(code, 0, err)
        self.assertIn("1. Write sk8r.toml (profile dev, preset django:", out)
        self.assertIn("python=venv inferred", out)
        self.assertIn("blocked until setup: program-missing", out)
        self.assertLess(
            out.index("1. Write"), out.index("schema_version") if "schema_version" in out else out.index("[run.dev]")
        )
        self.assertNotIn('"action":', out)

    def test_other_doctor_block_names_code(self):
        from sk8r.doctor import Finding, Fix, Report

        self.write()
        # The first diagnosis permits planning; a later failure must retain its code.
        from sk8r.doctor import diagnose

        ready = diagnose(self.root)
        blocked = Report((Finding("dir-missing", "block", "profile:dev", "missing", Fix("restore folder")),))
        with patch("sk8r.run.diagnose", side_effect=[ready, blocked, blocked]):
            code, out, err = run_cli("run", "--project", str(self.root), "--dry-run", "--t3", "off")
        self.assertEqual(code, 0, err)
        self.assertIn("doctor blocked: dir-missing", out)

    def test_required_env_without_default_is_not_setup_clearable(self):
        self.write(extra='[run.dev.env]\nrequired=["NEEDS_USER"]\n')
        code, out, err = run_cli("run", "--project", str(self.root), "--dry-run", "--t3", "off")
        self.assertEqual(code, 0, err)
        self.assertIn("no | doctor blocked: env-missing", out)
        self.assertNotIn("blocked until setup:", out)


class StopTests(TempDirTestCase):
    """macOS reports EPERM for a process group that has exited but is not yet reaped."""

    def test_stop_treats_permission_error_as_already_gone(self):
        import os
        import signal

        if not hasattr(os, "killpg"):
            self.skipTest("process groups are POSIX-only")
        process = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
        process.wait()
        with patch("sk8r.verify.os.killpg", side_effect=PermissionError(1, "Operation not permitted")) as kill:
            stop(process)
        self.assertEqual([call.args[1] for call in kill.call_args_list], [signal.SIGTERM, signal.SIGKILL])
