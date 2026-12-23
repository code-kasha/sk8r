"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Gemini 4 Helium, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

from sk8r.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, main

REPO_ROOT = Path(__file__).resolve().parents[1]


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def _parse_json(text: str) -> dict[str, Any]:
    data = json.loads(text)
    assert isinstance(data, dict)
    return data


def _init_git_repo(root: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)


def _python_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    src_path = str(REPO_ROOT / "src")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_path}{os.pathsep}{existing}" if existing else src_path
    if extra:
        env.update(extra)
    return env


class CliTests(unittest.TestCase):
    def test_cli_global_flags_and_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, other, state = Path(tmp) / "proj", Path(tmp) / "other", Path(tmp) / "state"
            root.mkdir()
            other.mkdir()
            _init_git_repo(root)

            code, out, err = _run_cli(["--json", "docs", "list"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertIn("code/cli.md", _parse_json(out)["topics"])

            code, out, err = _run_cli(["docs", "--json", "read", "code/cli.md"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertIn("CLI-D1", _parse_json(out)["content"])

            code, out, err = _run_cli(
                ["--project", str(other), "status", "--project", str(root), "--json"]
            )
            self.assertEqual(code, EXIT_OK, err)
            self.assertEqual(Path(_parse_json(out)["root"]), root.resolve())

            common = ["--project", str(root), "--state-dir", str(state), "--json"]
            code, out, err = _run_cli([*common, "setup", "plan", "--mode", "project"])
            self.assertEqual(code, EXIT_OK, err)
            plan_data = _parse_json(out)
            self.assertFalse(plan_data["is_empty"])

            code, out, _ = _run_cli([*common, "setup", "check", "--mode", "project"])
            self.assertEqual(code, EXIT_ERROR)
            self.assertFalse(_parse_json(out)["up_to_date"])

            code, out, err = _run_cli([*common, "setup", "apply", "--mode", "project", "--dry-run"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertTrue(_parse_json(out)["dry_run"])
            self.assertFalse((root / "sk8r.toml").exists())

            code, out, err = _run_cli(
                [*common, "setup", "apply", "--mode", "project", "--yes", "--expect-digest", plan_data["plan_digest"]]
            )
            self.assertEqual(code, EXIT_OK, err)
            self.assertTrue(_parse_json(out)["ok"])

            code, out, _ = _run_cli([*common, "setup", "check"])
            self.assertEqual(code, EXIT_OK)
            self.assertTrue(_parse_json(out)["up_to_date"])

            code, out, _ = _run_cli([*common, "doctor", "--quick"])
            self.assertEqual(code, EXIT_OK)
            self.assertTrue(_parse_json(out)["is_healthy"])

            code, out, err = _run_cli(
                [*common, "pulse", "set", "--in-progress", "Ship CLI", "--next", "Run CI"]
            )
            self.assertEqual(code, EXIT_OK, err)
            self.assertEqual(_parse_json(out)["next_step"], "Run CI")

            code, out, err = _run_cli([*common, "pulse", "read"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertEqual(_parse_json(out)["in_progress"], ["Ship CLI"])

            code, out, err = _run_cli(
                [*common, "pulse", "set", "--clear-in-progress", "--clear-next"]
            )
            self.assertEqual(code, EXIT_OK, err)
            cleared = _parse_json(out)
            self.assertEqual(cleared["in_progress"], [])
            self.assertIsNone(cleared["next_step"])

            code, out, err = _run_cli(
                [*common, "log", "append", "CLI smoke test", "--actor", "test"]
            )
            self.assertEqual(code, EXIT_OK, err)
            appended = _parse_json(out)
            self.assertEqual(appended["actor"], "test")
            self.assertIn("write_record_id", appended)

            code, out, err = _run_cli([*common, "log", "read", "--limit", "5"])
            self.assertEqual(code, EXIT_OK, err)
            entries = _parse_json(out)["entries"]
            self.assertEqual(entries[-1]["record_id"], appended["record_id"])
            self.assertEqual(entries[-1]["message"], "CLI smoke test")

    def test_cli_text_output_sanitization_and_local_mode_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lroot, lstate = Path(tmp) / "local-proj", Path(tmp) / "local-state"
            lroot.mkdir()

            code, _, err = _run_cli(
                ["--local", "setup", "plan", "--project", str(lroot), "--json"]
            )
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(_parse_json(err)["error"], "UnsafePathError")
            self.assertEqual(_parse_json(err)["message_id"], "core.09d")

            lbase = ["--project", str(lroot), "--state-dir", str(lstate)]
            code, _, err = _run_cli([*lbase, "setup", "apply", "--mode", "local", "--yes"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertEqual(list(lroot.iterdir()), [])
            self.assertTrue((lstate / "sk8r.toml").exists())

            largs = [*lbase, "--local"]
            code, out, err = _run_cli([*largs, "pulse", "set", "--next", "\x1b[31mSafe\x1b[0m"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertNotIn("\x1b", out)
            self.assertIn("Safe", out)

            (lstate / "log.md").write_text(
                "- \x1b[2J2026-01-01T00:00:00Z | log-1 | user | \x1b[31mHi\x1b[0m\n",
                encoding="utf-8",
            )
            code, out, err = _run_cli([*largs, "log", "read", "--limit", "2"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertNotIn("\x1b", out)
            self.assertIn("Hi", out)
            self.assertEqual(list(lroot.iterdir()), [])

            mroot, mstate = Path(tmp) / "mixed", Path(tmp) / "mixed-state"
            mroot.mkdir()
            mbase = ["--project", str(mroot), "--state-dir", str(mstate)]
            code, _, err = _run_cli([*mbase, "setup", "apply", "--mode", "project", "--yes"])
            self.assertEqual(code, EXIT_OK, err)

            hist = mstate / "undo" / "history.jsonl"
            raw = hist.read_text(encoding="utf-8")
            first_id = json.loads(raw.splitlines()[0])["record_id"]
            hist.write_text(raw.replace(first_id, f"\x1b[31m{first_id}\x1b[0m"), encoding="utf-8")
            code, out, err = _run_cli([*mbase, "undo", "list"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertNotIn("\x1b", out)

            code, _, err = _run_cli([*mbase, "--local", "undo", "restore", "--yes", "--json"])
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(_parse_json(err)["error"], "UnsafePathError")
            self.assertTrue((mroot / "sk8r.toml").exists())
            self.assertTrue((mroot / "TODO.md").exists())

            (mroot / "sk8r.toml").write_text("not = [valid toml", encoding="utf-8")
            code, out, _ = _run_cli([*mbase, "doctor", "--quick"])
            self.assertEqual(code, EXIT_ERROR)
            self.assertIn("[broken]", out)

    def test_cli_error_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plain, state = Path(tmp) / "plain", Path(tmp) / "state"
            plain.mkdir()
            missing = Path(tmp) / "missing-proj"
            not_a_dir = Path(tmp) / "a-file.txt"
            not_a_dir.write_text("hi\n", encoding="utf-8")
            base = ["--project", str(plain), "--state-dir", str(state), "--json"]

            cases = (
                (["docs", "read", "../pyproject.toml", "--json"], EXIT_USAGE, "CliUsageError"),
                (["docs", "read", "code/does_not_exist.md", "--json"], EXIT_ERROR, "FileNotFoundError"),
                (["status", "--project", str(plain), "--json"], EXIT_ERROR, "NotAGitRepositoryError"),
                (["--local", "setup", "plan", "--mode", "project", *base], EXIT_USAGE, "CliUsageError"),
                (["pulse", "set", *base], EXIT_USAGE, "CliUsageError"),
                (["log", "read", "--limit", "0", *base], EXIT_USAGE, "CliUsageError"),
                (["--project", str(missing), "log", "append", "nope", "--json"], EXIT_USAGE, "CliUsageError"),
                (["--project", str(missing), "pulse", "set", "--next", "x", "--json"], EXIT_USAGE, "CliUsageError"),
                (["--project", str(missing), "doctor", "--json"], EXIT_USAGE, "CliUsageError"),
                (["--project", str(not_a_dir), "doctor", "--json"], EXIT_USAGE, "CliUsageError"),
            )
            for argv, expected_code, expected_err in cases:
                code, _, err = _run_cli(argv)
                self.assertEqual(code, expected_code)
                self.assertEqual(_parse_json(err)["error"], expected_err)
            self.assertFalse(missing.exists())

            cp1252 = subprocess.run(
                [sys.executable, "-m", "sk8r", *base[:-1], "log", "append", "done \u2713"],
                capture_output=True,
                text=True,
                encoding="cp1252",
                env=_python_env({"PYTHONIOENCODING": "cp1252"}),
                check=False,
            )
            self.assertEqual(cp1252.returncode, EXIT_OK, cp1252.stderr)
            self.assertIn("done \u2713", (plain / "log.md").read_text(encoding="utf-8"))

            ver = subprocess.run(
                [sys.executable, "-m", "sk8r", "--version"],
                capture_output=True,
                text=True,
                env=_python_env(),
                check=False,
            )
            self.assertEqual(ver.returncode, EXIT_OK)
            self.assertIn("sk8r ", ver.stdout)


if __name__ == "__main__":
    unittest.main()
