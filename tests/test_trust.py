"""Repository trust: a project's commands run only after the user has seen them (H3, T3)."""

import io
import json
import subprocess
import sys
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from support import TrustTestCase, init_repo, run_cli, write_config

from sk8r import trust
from sk8r.config import load_config
from sk8r.doctor import diagnose


def marker_command(marker: Path) -> list[str]:
    """A command that records it ran by creating ``marker``."""
    return [sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"]


class TrustTests(TrustTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "repo")
        self.ran = self.tmp / "ran.txt"
        self.setup_ran = self.tmp / "setup.txt"
        self.write()
        self.git("add", "-A")
        self.git("-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "base")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True).stdout

    def write(self, command=None, extra=""):
        command = command or marker_command(self.ran)
        write_config(
            self.root,
            'schema_version = 1\n[project]\nname = "demo"\n'
            "[run.dev]\n"
            f'tabs = [{{ title = "app", commands = [{json.dumps(command)}], check_url = "http://127.0.0.1:8765/" }}]\n'
            'variants = { lan = { replace = { app = [["python", "-V"]] } } }\n'
            "[[run.dev.setup]]\n"
            'description = "install"\n'
            f"commands = [{json.dumps(marker_command(self.setup_ran))}]\n"
            '[run.dev.env]\nfile = ".env"\ndefaults = { SECRET_KEY = "super-secret-value" }\n' + extra,
        )

    def config(self):
        return load_config(self.root)

    # The surface and its fingerprint

    def test_surface_covers_what_runs_and_hides_values(self):
        lines = trust.surface(self.config())
        text = "\n".join(lines)
        for fragment in (
            "dev: tab app in .:",
            "dev (lan): tab app:",
            'dev: setup "install" in .:',
            "dev: start check app -> http://127.0.0.1:8765/",
            "dev: app settings file .env",
            "dev: app setting default SECRET_KEY (value #",
        ):
            self.assertIn(fragment, text)
        self.assertNotIn("super-secret-value", text)
        self.assertEqual(trust.fingerprint(lines), trust.fingerprint(trust.surface(self.config())), "stable")
        path = self.root / "sk8r.toml"
        path.write_text(
            path.read_text(encoding="utf-8").replace(
                "[run.dev]\n", '[run.dev]\nsetup_on_worktree = true\nrequires = ["sk8r.toml"]\n'
            ),
            encoding="utf-8",
        )
        text = "\n".join(trust.surface(self.config()))
        self.assertIn("dev: requires sk8r.toml", text)
        self.assertIn("dev: setup runs automatically on new T3 worktrees", text)

    def test_needed_trusted_changed_and_back(self):
        config = self.config()
        self.assertEqual(trust.status(config).state, "needed")
        trust.record(config, "test")
        self.assertTrue(trust.status(self.config()).trusted)
        self.write(["python", "-c", "print('new')"])
        changed = trust.status(self.config())
        self.assertEqual(changed.state, "changed")
        self.assertTrue(any("print('new')" in line for line in changed.added))
        self.assertTrue(any(str(self.ran.name) in line for line in changed.removed))
        self.write()
        self.assertTrue(trust.status(self.config()).trusted)

    def test_any_change_asks_again(self):
        trust.record(self.config(), "test")
        for extra in ('[run.other]\ntabs = [{ title = "x", commands = [["python", "-V"]] }]\n',):
            self.write(extra=extra)
            self.assertEqual(trust.status(self.config()).state, "changed")
        self.write()
        config = self.config()
        text = (self.root / "sk8r.toml").read_text(encoding="utf-8").replace("super-secret-value", "other")
        (self.root / "sk8r.toml").write_text(text, encoding="utf-8")
        self.assertEqual(trust.status(self.config()).state, "changed", "a changed default value must ask again")
        self.assertTrue(trust.status(config).trusted)

    # Where approvals live

    def test_store_is_outside_the_repository_and_repository_copies_are_ignored(self):
        store = trust.store_path()
        self.assertFalse(store.is_relative_to(self.root))
        trust.record(self.config(), "test")
        self.assertTrue(store.exists())
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), b"")
        self.assertFalse((self.root / ".git" / "sk8r" / "trust.json").exists())
        # An archive could carry a pre-approved record inside .git; it is never read.
        trust.revoke(self.root)
        planted = self.root / ".git" / "sk8r" / "trust.json"
        planted.parent.mkdir(parents=True, exist_ok=True)
        planted.write_text(store.read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(trust.status(self.config()).state, "needed")

    def test_invalid_store_trusts_nothing(self):
        store = trust.store_path()
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text("{not json", encoding="utf-8")
        with self.assertRaises(trust.TrustError):
            trust.status(self.config())
        with (
            mock.patch("sys.stdin.isatty", return_value=True),
            mock.patch("builtins.input", return_value="y"),
            redirect_stderr(io.StringIO()) as err,
        ):
            self.assertFalse(trust.ensure(self.config(), how="test"))
        self.assertIn("Nothing was trusted.", err.getvalue())
        self.assertEqual(store.read_text(encoding="utf-8"), "{not json")
        codes = [f.code for f in diagnose(self.root).findings]
        self.assertIn("trust-invalid", codes)

    # Asking

    def test_ensure_refuses_without_terminal_and_asks_with_one(self):
        with mock.patch("sys.stdin.isatty", return_value=False):
            _, err = self.capture(lambda: self.assertFalse(trust.ensure(self.config(), how="test")))
        self.assertIn("not yet approved", err)
        self.assertIn("sk8r trust --yes", err)
        self.assertIn("  Programs:\n", err)
        with mock.patch("sys.stdin.isatty", return_value=True), mock.patch("builtins.input", return_value="n"):
            self.capture(lambda: self.assertFalse(trust.ensure(self.config(), how="test")))
        self.assertEqual(trust.status(self.config()).state, "needed")
        with mock.patch("sys.stdin.isatty", return_value=True), mock.patch("builtins.input", return_value="y"):
            self.capture(lambda: self.assertTrue(trust.ensure(self.config(), how="test")))
        self.assertTrue(trust.status(self.config()).trusted)

    def capture(self, function):
        import contextlib
        import io

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            function()
        return out.getvalue(), err.getvalue()

    # Commands that run project code

    def test_start_here_runs_only_after_approval_and_asks_again_after_a_change(self):
        with mock.patch("sys.stdin.isatty", return_value=False):
            code, _, err = run_cli("start", "dev", "--tab", "app", "--here", "--no-check", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertFalse(self.ran.exists())
        self.assertIn("not yet approved", err)
        self.assertEqual(run_cli("trust", "--yes", "--project", str(self.root))[0], 0)
        code, _, err = run_cli("start", "dev", "--tab", "app", "--here", "--no-check", "--project", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertTrue(self.ran.exists())
        self.ran.unlink()
        other = self.tmp / "other.txt"
        self.write(marker_command(other))
        with mock.patch("sys.stdin.isatty", return_value=False):
            code, _, err = run_cli("start", "dev", "--tab", "app", "--here", "--no-check", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn("changed since you approved them", err)
        # G9: the changes are named, after the full list, right above the question.
        self.assertIn("  Changed since you approved them (1 added, 1 removed):", err)
        self.assertIn("    added: dev: tab app", err)
        self.assertIn("    removed: dev: tab app", err)
        self.assertLess(err.index("All commands now:"), err.index("Changed since you approved them"))
        findings = json.loads(run_cli("doctor", "--json", "--project", str(self.root))[1])["findings"]
        message = next(f["message"] for f in findings if f["code"] == "trust-changed")
        self.assertIn("(1 added, 1 removed): added: dev: tab app", message)
        self.assertIn("; removed: dev: tab app", message)
        self.assertFalse(other.exists())

    def test_start_dry_run_reports_without_asking(self):
        code, out, _ = run_cli("start", "dev", "--dry-run", "--no-check", "--project", str(self.root))
        self.assertEqual(code, 0)
        self.assertIn("trust: needed", out)
        self.assertFalse(self.ran.exists())

    def test_setup_yes_does_not_approve_commands(self):
        with mock.patch("sys.stdin.isatty", return_value=False):
            code, _, err = run_cli("setup", "dev", "--yes", "--project", str(self.root))
        self.assertEqual(code, 1)
        self.assertFalse(self.setup_ran.exists())
        self.assertIn("sk8r trust --yes", err)
        self.assertEqual(trust.status(self.config()).state, "needed")

    def test_verify_asks_before_launching(self):
        with (
            mock.patch("sys.stdin.isatty", return_value=False),
            mock.patch("sk8r.verify.verify_tab") as verify_tab,
        ):
            code, _, _ = run_cli("verify", "dev", "--tab", "app", "--project", str(self.root))
        self.assertEqual(code, 1)
        verify_tab.assert_not_called()

    # sk8r trust

    def test_trust_command_show_approve_revoke(self):
        code, out, _ = run_cli("trust", "--json", "--project", str(self.root))
        data = json.loads(out)
        self.assertEqual((code, data["trust_version"], data["state"]), (0, 1, "needed"))
        self.assertFalse(Path(data["store"]).is_relative_to(self.root))
        code, out, _ = run_cli("trust", "--project", str(self.root))
        self.assertIn("sk8r trust --yes", out)
        self.assertEqual(
            json.loads(run_cli("trust", "--yes", "--json", "--project", str(self.root))[1])["state"], "trusted"
        )
        code, out, _ = run_cli("trust", "--revoke", "--project", str(self.root))
        self.assertIn("Approval removed.", out)
        self.assertIn("Nothing to revoke", run_cli("trust", "--revoke", "--project", str(self.root))[1])
        self.assertEqual(trust.status(self.config()).state, "needed")

    def test_text_lists_each_resolution_once_and_links_commands_to_it(self):
        write_config(
            self.root,
            'schema_version = 1\n[project]\nname = "demo"\n'
            '[[run.dev.tabs]]\ntitle = "one"\ndir = "a"\ncommands = [["./tool", "first"], ["./tool", "second"]]\n'
            '[[run.dev.tabs]]\ntitle = "two"\ndir = "b"\ncommands = [["./tool", "third"]]\n',
        )

        def resolve(_root, folder, _program):
            return str(folder / "tool")

        with mock.patch("sk8r.start.describe_program", side_effect=resolve):
            code, out, err = run_cli("trust", "--project", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertIn('"first"] [program 1]', out)
        self.assertIn('"second"] [program 1]', out)
        self.assertIn('"third"] [program 2]', out)
        for number, folder in enumerate(("a", "b"), start=1):
            path = str(self.root / folder / "tool")
            self.assertEqual(out.count(path), 1)
            self.assertIn(f"    {number}. ./tool: {path}", out)

    def test_doctor_reports_trust(self):
        def code():
            return next(f.code for f in diagnose(self.root).findings if f.subject == "trust")

        self.assertEqual(code(), "trust-needed")
        trust.record(self.config(), "test")
        self.assertEqual(code(), "trust-ready")
        self.write(["python", "-V"])
        self.assertEqual(code(), "trust-changed")

    # sk8r run

    def test_run_plan_shows_commands_and_one_approval_records_them(self):
        code, out, _ = run_cli("run", "--dry-run", "--json", "--t3", "off", "--project", str(self.root))
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["trust"]["state"], "needed")
        section = [a for a in data["plan"] if a["action"] == "trust"]
        self.assertEqual(len(section), 1)
        self.assertIn("  Programs:\n", section[0]["description"])
        code, out, _ = run_cli("run", "--dry-run", "--t3", "off", "--project", str(self.root))
        self.assertEqual(code, 0)
        self.assertIn("Approve the commands this project runs (first time", out)
        self.assertEqual(trust.status(self.config()).state, "needed", "a dry run approves nothing")
        code, out, err = run_cli(
            "run", "--yes", "--json", "--no-verify", "--no-env", "--t3", "off", "--project", str(self.root)
        )
        self.assertTrue(self.setup_ran.exists(), err)
        self.assertEqual(json.loads(out)["trust"]["state"], "trusted")

    def test_run_without_execution_needs_no_approval(self):
        code, out, _ = run_cli(
            "run",
            "--dry-run",
            "--json",
            "--no-setup",
            "--no-env",
            "--no-verify",
            "--t3",
            "off",
            "--project",
            str(self.root),
        )
        self.assertEqual(code, 0)
        self.assertFalse(any(a["action"] == "trust" for a in json.loads(out)["plan"]))


class SelfWrittenTests(TrustTestCase):
    """Configuration sk8r writes itself is approved; someone else's commands are not."""

    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "site")
        (self.root / "index.html").write_text("hello", encoding="utf-8")

    def test_init_preset_is_trusted(self):
        code, _, err = run_cli("init", "--preset", "python-server", "--project", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertTrue(trust.status(load_config(self.root)).trusted)

    def test_init_does_not_approve_existing_foreign_commands(self):
        write_config(
            self.root,
            'schema_version = 1\n[project]\nname = "site"\n[run.evil]\ntabs = [{ title = "x", commands = [["python", "-V"]] }]\n',
        )
        code, out, err = run_cli("init", "--preset", "python-server", "--project", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertIn("not approved on this machine", out)
        self.assertEqual(trust.status(load_config(self.root)).state, "needed")

    def test_init_extends_an_approved_configuration(self):
        write_config(
            self.root,
            'schema_version = 1\n[project]\nname = "site"\n[run.mine]\ntabs = [{ title = "x", commands = [["python", "-V"]] }]\n',
        )
        trust.record(load_config(self.root), "test")
        self.assertEqual(run_cli("init", "--preset", "python-server", "--project", str(self.root))[0], 0)
        self.assertTrue(trust.status(load_config(self.root)).trusted)

    def test_run_trusts_what_it_writes(self):
        subprocess.run(["git", "-C", str(self.root), "add", "-A"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-qm", "b"],
            check=True,
        )
        code, out, err = run_cli(
            "run",
            "--yes",
            "--json",
            "--no-setup",
            "--no-env",
            "--no-verify",
            "--t3",
            "off",
            "--project",
            str(self.root),
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["trust"]["state"], "trusted")
        self.assertEqual(trust.status(load_config(self.root)).state, "trusted")
