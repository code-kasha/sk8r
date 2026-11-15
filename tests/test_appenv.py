import contextlib
import io
import json
import tempfile
import tomllib
import unittest
from pathlib import Path

from support import init_repo, run_cli

from sk8r.appenv import apply, inspect, parse, validate
from sk8r.config import parse_config
from sk8r.doctor import profile_findings
from sk8r.journal import location, undo
from sk8r.setup import setup_profile
from sk8r.start import build_plan, start_findings


class EnvTests(unittest.TestCase):
    def test_optional_summary(self):
        from sk8r.appenv import describe_missing

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            describe_missing(["REQUIRED", *[f"OPTION{i}" for i in range(12)]], {"required": ["REQUIRED"]})
        text = out.getvalue()
        self.assertIn("Required app settings not set: REQUIRED", text)
        self.assertIn("Optional app settings, not set: OPTION0", text)
        self.assertIn("and 4 more (see .env.example)", text)
        self.assertNotIn("OPTION8", text)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = init_repo(Path(self.temp.name))
        self.env = {
            "required": ["DATABASE_URL", "SECRET_KEY", "DEBUG", "ALLOWED_HOSTS"],
            "defaults": {
                "DATABASE_URL": "sqlite:///fake.sqlite3",
                "SECRET_KEY": "{generate:secret}",
                "DEBUG": "fake-debug",
                "ALLOWED_HOSTS": "fake-host",
            },
        }
        self.out = io.StringIO()
        self.err = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.out))
        self.enterContext(contextlib.redirect_stderr(self.err))

    def config(self):
        return parse_config(
            tomllib.loads(
                'schema_version=1\n[project]\nname="fake"\n[run.dev]\n[[run.dev.tabs]]\ntitle="server"\ncommands=[["python", "-V"]]\n'
            ),
            source=self.root / "sk8r.toml",
        )

    def assert_private(self):
        output = self.out.getvalue() + self.err.getvalue()
        journal = location(self.root)
        if journal.exists():
            output += journal.read_text()
        for value in ["sqlite:///fake.sqlite3", "fake-debug", "fake-host", "keep-secret"]:
            self.assertNotIn(value, output)

    def test_reader(self):
        raw = b'\xef\xbb\xbfexport A="" # comment\r\nB=hi # comment\r\nA=last\r\nC=\'\'\r\nD= #empty\r\nE="with # hash"\r\n'
        result = parse(raw)
        self.assertFalse(result["A"][1])
        self.assertEqual(result["A"][0], 2)
        self.assertTrue(result["C"][1])
        self.assertTrue(result["D"][1])
        self.assertFalse(result["E"][1])

    def test_validation(self):
        for env in (
            {"file": "../oops"},
            {"file": "."},
            {"required": ["bad-key"]},
            {"defaults": {"X": "{unknown}"}},
            {"defaults": {"X": "bad\nline"}},
            {"file": 42},
        ):
            self.assertTrue(validate(env))
        self.assertFalse(validate(self.env))

    def test_lead_fixture_and_undo(self):
        example = self.root / ".env.example"
        example.write_bytes(b"ALLOWED_HOSTS=\nDATABASE_URL=\nDEBUG=\nDJANGO_ENV=\nSECRET_KEY=\nVITE_API_URL=\n")
        path = self.root / ".env"
        original = b'\xef\xbb\xbf# untouched\r\nDATABASE_URL="" # keep\r\nSECRET_KEY=keep-secret\r\n'
        path.write_bytes(original)
        apply(self.root, self.env)
        new = path.read_bytes()
        self.assertIn(b'DATABASE_URL="sqlite:///fake.sqlite3" # keep\r\n', new)
        self.assertIn(b"SECRET_KEY=keep-secret\r\n", new)
        self.assertEqual(inspect(self.root, self.env)[2], ["DJANGO_ENV", "VITE_API_URL"])
        self.assertEqual(new.count(b"# Added by"), 1)
        self.assertFalse((location(self.root).parent / "journal").exists())
        self.assert_private()
        self.assertEqual(undo(self.root, yes=True), 0)
        self.assertEqual(path.read_bytes(), original)

    def test_append_and_undo(self):
        path = self.root / ".env"
        path.write_bytes(b"# no newline")
        apply(self.root, self.env)
        self.assertTrue(path.read_bytes().startswith(b"# no newline\n# Added by"))
        self.assert_private()
        self.assertEqual(undo(self.root, yes=True), 0)
        self.assertEqual(path.read_bytes(), b"# no newline")

    def test_create_secrets_and_undo(self):
        path = self.root / ".env"
        apply(self.root, self.env)
        first = path.read_bytes()
        self.assertEqual(undo(self.root, yes=True), 0)
        self.assertFalse(path.exists())
        apply(self.root, self.env)
        second = path.read_bytes()
        self.assertNotEqual(first, second)
        for raw in (first, second):
            secret = next(line for line in raw.decode().splitlines() if line.startswith("SECRET_KEY="))[12:]
            self.assertNotIn(secret, self.out.getvalue() + location(self.root).read_text())
        self.assert_private()

    def test_edited_since_skipped(self):
        for initial in (None, b"# before\n", b"DATABASE_URL=\n"):
            with self.subTest(initial=initial):
                path = self.root / ".env"
                if initial is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(initial)
                apply(self.root, self.env)
                changed = path.read_bytes() + b"# user edit\n"
                path.write_bytes(changed)
                self.assertEqual(undo(self.root, yes=True), 1)
                self.assertEqual(path.read_bytes(), changed)
        self.assert_private()

    def test_nonempty_last_wins(self):
        path = self.root / ".env"
        path.write_bytes(b"SECRET_KEY=\nSECRET_KEY=keep-secret\nDATABASE_URL=old\nDATABASE_URL=\n")
        apply(self.root, self.env)
        self.assertIn(b"SECRET_KEY=\nSECRET_KEY=keep-secret", path.read_bytes())
        self.assertIn(b'DATABASE_URL=old\nDATABASE_URL="sqlite:///fake.sqlite3"', path.read_bytes())
        self.assert_private()

    def test_required_not_defaults(self):
        env = {"defaults": {"UNUSED": "value"}, "required": ["REQUIRED"]}
        apply(self.root, env)
        self.assertFalse((self.root / ".env").exists())
        self.assertEqual(inspect(self.root, env)[2], ["REQUIRED"])

    def test_setup_doctor_start(self):
        from dataclasses import replace

        config = self.config()
        config.run["dev"] = replace(config.run["dev"], env=self.env)
        findings = [f for f in profile_findings(config, "dev") if f.code == "env-missing"]
        self.assertEqual(findings[0].level, "warn")
        self.assertEqual(findings[0].fix.command, ("sk8r", "setup", "dev"))
        self.assertTrue(
            any(
                f.code == "env-missing" and f.level == "block"
                for f in start_findings(config, build_plan(config, "dev"))
            )
        )
        setup_profile(config, "dev", dry_run=True)
        self.assertFalse((self.root / ".env").exists())
        setup_profile(config, "dev", yes=True)
        self.assertFalse(any(f.code == "env-missing" for f in profile_findings(config, "dev")))
        self.assert_private()

    def test_example_optional_keys_do_not_block_backend(self):
        from dataclasses import replace

        (self.root / ".env.example").write_bytes(b"DATABASE_URL=\nDEBUG=\nALLOWED_HOSTS=\nDJANGO_ENV=\nVITE_API_URL=\n")
        (self.root / ".env").write_bytes(b"# keep\r\nDATABASE_URL=\r\nSECRET_KEY=keep-secret\r\nDJANGO_ENV=\r\n")
        config = self.config()
        config.run["dev"] = replace(config.run["dev"], env={"defaults": self.env["defaults"]})
        plan = build_plan(config, "dev")
        before = start_findings(config, plan)
        blocking = [f for f in before if f.code == "env-missing"]
        self.assertEqual(len(blocking), 1)
        self.assertEqual(blocking[0].level, "block")
        self.assertEqual(blocking[0].message, "Missing or empty app settings: DATABASE_URL, DEBUG, ALLOWED_HOSTS")
        setup_profile(config, "dev", yes=True)
        for findings in (profile_findings(config, "dev"), start_findings(config, plan)):
            self.assertFalse(any(f.code == "env-missing" for f in findings))
            warning = next(f for f in findings if f.code == "env-unset")
            self.assertEqual(warning.level, "warn")
            self.assertEqual(
                warning.message, "not set: DJANGO_ENV, VITE_API_URL; set them in .env if the app needs them"
            )
        config.run["dev"] = replace(config.run["dev"], env={"required": ["DJANGO_ENV"]})
        findings = start_findings(config, plan)
        blocking = next(f for f in findings if f.code == "env-missing")
        self.assertEqual(blocking.level, "block")
        self.assertEqual(blocking.message, "Missing or empty app settings: DJANGO_ENV")
        self.assert_private()

    def test_run_json_plan(self):
        text = 'schema_version=1\n[project]\nname="fake"\n[run.dev]\n[[run.dev.tabs]]\ntitle="server"\ncommands=[["python","-V"]]\n[run.dev.env]\nrequired=["DEBUG"]\n[run.dev.env.defaults]\nDEBUG="fake-debug"\n'
        (self.root / "sk8r.toml").write_text(text, encoding="utf-8")
        _, out, err = run_cli("run", "--project", str(self.root), "--dry-run", "--json", "--t3", "off")
        self.assertEqual(json.loads(out)["env"]["dev"]["would_add"], ["DEBUG"])
        self.assertNotIn("fake-debug", out + err)


if __name__ == "__main__":
    unittest.main()
