"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any

from sk8r.cli import EXIT_ERROR, EXIT_OK, EXIT_USAGE, main
from sk8r.guard import check_guard
from sk8r.trucks.shared.explanations import from_decision
from tests.support import copy_repo, git_run

_POLICY_TOML = """schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
leads = ["claude-opus-5-5", "gpt-6.3-astra"]
agreement = "AGENTS.md"
never_create = [".env", "**/*.pem"]

[teammates.claude-opus-5-5]
display_name = "Claude Opus 5.5"
model = "claude-opus-5-5"
role = "Lead"

[teammates.gpt-6-3-astra]
display_name = "GPT-6.3 Astra"
model = "gpt-6.3-astra"
role = "Lead"

[teammates.gemini-4-neon]
display_name = "Gemini 4 Neon"
model = "gemini-4-neon"
role = "Implementation"
"""


def _git(cwd: Path, *args: str) -> None:
    git_run(cwd, *args)


def _make_committed_repo(root: Path, *, policy: str = _POLICY_TOML, agreement: str = "# Rules\n") -> None:
    copy_repo(root, files={"sk8r.toml": policy, "AGENTS.md": agreement}, commit_message="init policy")


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def _parse_json(text: str) -> dict[str, Any]:
    data = json.loads(text)
    assert isinstance(data, dict)
    return data


class GuardTests(unittest.TestCase):
    def test_guard_allows_listed_model_and_blocks_unlisted_naming_leads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            _make_committed_repo(root)

            for model in ("gemini-4-neon", "claude-opus-5-5", "gpt-6.3-astra", "gpt-6-3-astra"):
                res = check_guard(root, model=model, target_path="src/app.py")
                self.assertTrue(res.allowed, res.reason)
                self.assertEqual(res.code, "ok")
                self.assertEqual(res.leads, ("claude-opus-5-5", "gpt-6.3-astra"))

            denied = check_guard(root, model="unknown-bot", target_path="src/app.py")
            self.assertFalse(denied.allowed)
            self.assertEqual(denied.code, "unlisted_model")
            self.assertIn("Only the owner", denied.next_step)
            self.assertNotIn("gpt-6.3-astra", denied.next_step)

    def test_staged_policy_edit_is_visible_even_when_worktree_matches_head(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            _make_committed_repo(root)
            for name, code in (("sk8r.toml", "tampered_policy"), ("AGENTS.md", "tampered_agreement")):
                path = root / name
                original = path.read_bytes()
                path.write_bytes(original + b"\n# staged\n")
                _git(root, "add", name)
                path.write_bytes(original)
                _git(root, "diff", "--quiet", "HEAD", "--", name)
                self.assertEqual(check_guard(root).code, code)
                _git(root, "add", name)

    def test_guard_detects_missing_uncommitted_tampered_and_symlinked_policy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "empty"
            empty.mkdir()
            res = check_guard(empty, model="gemini-4-neon")
            self.assertFalse(res.allowed)
            self.assertEqual(res.code, "missing_policy")

            uncommitted = Path(tmp) / "uncommitted"
            uncommitted.mkdir()
            _git(uncommitted, "init", "-q")
            (uncommitted / "sk8r.toml").write_text(_POLICY_TOML, encoding="utf-8")
            (uncommitted / "AGENTS.md").write_text("# Rules\n", encoding="utf-8")
            res = check_guard(uncommitted, model="gemini-4-neon")
            self.assertFalse(res.allowed)
            self.assertEqual(res.code, "no_git_baseline")

            tampered = Path(tmp) / "tampered"
            _make_committed_repo(tampered)
            (tampered / "AGENTS.md").write_text("# Weakened rules\n", encoding="utf-8")
            res = check_guard(tampered, model="gemini-4-neon")
            self.assertFalse(res.allowed)
            self.assertEqual(res.code, "tampered_agreement")

            (tampered / "AGENTS.md").write_text("# Rules\n", encoding="utf-8")
            (tampered / "sk8r.toml").write_text(_POLICY_TOML + "\n# edit\n", encoding="utf-8")
            res = check_guard(tampered, model="gemini-4-neon")
            self.assertFalse(res.allowed)
            self.assertEqual(res.code, "tampered_policy")

            bad_policy = _POLICY_TOML.replace('agreement = "AGENTS.md"', 'agreement = "../outside.md"')
            escaping = Path(tmp) / "escaping"
            _make_committed_repo(escaping, policy=bad_policy)
            res = check_guard(escaping, model="gemini-4-neon")
            self.assertFalse(res.allowed)
            self.assertEqual(res.code, "invalid_policy")

    def test_guard_blocks_owner_managed_and_never_create_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            _make_committed_repo(root)

            for protected in ("sk8r.toml", "AGENTS.md"):
                res = check_guard(root, model="gemini-4-neon", target_path=protected)
                self.assertFalse(res.allowed)
                self.assertEqual(res.code, "protected_path")
                self.assertIn("claude-opus-5-5", res.next_step)

            for other_case in ("SK8R.TOML", "agents.md"):
                with self.subTest(system="windows" if os.name == "nt" else "posix", path=other_case):
                    res = check_guard(root, model="gemini-4-neon", target_path=other_case)
                    if os.name == "nt":
                        self.assertFalse(res.allowed)
                        self.assertEqual(res.code, "protected_path")
                    else:
                        self.assertTrue(res.allowed)

            for forbidden in (".env", "certs/dev.pem", "key.pem", "../escape.py"):
                res = check_guard(root, model="gemini-4-neon", target_path=forbidden)
                self.assertFalse(res.allowed, f"Expected {forbidden} to be blocked")
                self.assertEqual(res.code, "forbidden_path")

            root_only = _POLICY_TOML.replace('never_create = [".env", "**/*.pem"]', 'never_create = ["*.pem"]')
            scoped = Path(tmp) / "scoped"
            _make_committed_repo(scoped, policy=root_only)
            self.assertFalse(check_guard(scoped, model="gemini-4-neon", target_path="key.pem").allowed)
            self.assertTrue(check_guard(scoped, model="gemini-4-neon", target_path="certs/dev.pem").allowed)

    def test_guard_cli_keeps_private_details_out_of_text_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            _make_committed_repo(root)
            base = ["--project", str(root), "--state-dir", str(Path(tmp) / "state"), "guard", "check"]
            for model, path, visible in (
                ("gemini-4-neon", "src/ok.py", "src/ok.py"),
                ("gemini-4-neon", ".env", ".env"),
                ("gemini-4-neon", "private/key.pem", None),
                ("unknown", "private/key.pem", None),
                ("gemini-4-neon", "AGENTS.md", None),
            ):
                for flags in ([], ["--json"]):
                    code, out, err = _run_cli([*base, "--model", model, "--path", path, *flags])
                    self.assertEqual(code, EXIT_OK if path == "src/ok.py" else EXIT_ERROR)
                    for marker in ("claude-opus-5-5", "gpt-6.3-astra", "private", "key.pem", "*.pem", "AGENTS.md"):
                        self.assertNotIn(marker, out + err)
                    if flags:
                        data = _parse_json(out)
                        self.assertEqual(data["leads"], [])
                        self.assertIsNone(data["agreement_path"])
                        self.assertEqual(data["target_path"], visible)
                    elif path == ".env":
                        self.assertIn("File: .env", out)
            invalid = Path(tmp) / "invalid"
            _make_committed_repo(invalid, policy=_POLICY_TOML.replace("**/*.pem", "../PRIVATE_PATTERN"))
            refusal = from_decision(check_guard(invalid)).text()
            self.assertIn("agents.never_create", refusal)
            self.assertNotIn("PRIVATE_PATTERN", refusal)
            base[1] = str(invalid)
            for flags in ([], ["--json"]):
                code, out, err = _run_cli([*base, *flags])
                self.assertEqual(code, EXIT_ERROR)
                self.assertIn("invalid_policy", out)
                self.assertIn("agents.never_create", out)
                self.assertNotIn("PRIVATE_PATTERN", out + err)

    @unittest.skipUnless(os.name == "nt", "Windows streams")
    def test_guard_cli_refuses_stream_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            _make_committed_repo(root)
            for path in (".env::$DATA", "AGENTS.md:stream", "dir/file:stream", "sk8r.toml::$DATA"):
                code, out, _ = _run_cli(["--project", str(root), "guard", "check", "--path", path, "--json"])
                self.assertEqual(code, EXIT_ERROR)
                self.assertFalse(_parse_json(out)["allowed"])
                self.assertNotIn(path, out)

    def test_doctor_names_invalid_settings_without_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            _make_committed_repo(root)
            base = ["--project", str(root), "--state-dir", str(Path(tmp) / "state"), "doctor", "--quick"]
            for old, new, key in (
                ("**/*.pem", "../PRIVATE_pattern", "agents.never_create"),
                ("AGENTS.md", "../PRIVATE_path", "agents.agreement"),
                ('"claude-opus-5-5"', '"PRIVATE_lead"', "agents.leads"),
                ('name = "demo"', 'name = "PRIVATE value"', "project.name"),
                ('name = "demo"', 'plan = "../PRIVATE_plan"', "project.plan"),
            ):
                (root / "sk8r.toml").write_text(_POLICY_TOML.replace(old, new, 1), encoding="utf-8")
                for flags in ([], ["--json"]):
                    code, out, err = _run_cli([*base, *flags])
                    self.assertEqual(code, EXIT_ERROR, out)
                    self.assertIn(key, out)
                    self.assertNotIn("PRIVATE", out + err)
                    self.assertNotIn("gpt-6.3-astra", out + err)

    def test_cli_guard_check_and_explicit_setup_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            state = Path(tmp) / "state"
            _make_committed_repo(root)
            base = ["--project", str(root), "--state-dir", str(state), "--json"]

            code, out, err = _run_cli(
                [*base, "guard", "check", "--model", "gemini-4-neon", "--path", "src/ok.py"]
            )
            self.assertEqual(code, EXIT_OK, err)
            data = _parse_json(out)
            self.assertTrue(data["allowed"])
            self.assertEqual(data["code"], "ok")

            code, out, _ = _run_cli(
                [*base, "guard", "check", "--model", "unlisted-bot", "--path", "src/ok.py"]
            )
            self.assertEqual(code, EXIT_ERROR)
            denied = _parse_json(out)
            self.assertFalse(denied["allowed"])
            self.assertEqual(denied["code"], "unlisted_model")
            self.assertEqual(denied["leads"], [])

            fresh = Path(tmp) / "fresh"
            fresh.mkdir()
            fresh_state = Path(tmp) / "fresh-state"
            fbase = ["--project", str(fresh), "--state-dir", str(fresh_state), "--json"]

            code, _, err = _run_cli([*fbase, "setup", "plan"])
            self.assertEqual(code, EXIT_USAGE)
            self.assertEqual(_parse_json(err)["error"], "CliUsageError")
            self.assertFalse((fresh / "sk8r.toml").exists())

            code, out, err = _run_cli([*fbase, "setup", "apply", "--mode", "project", "--yes"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertTrue((fresh / "sk8r.toml").exists())

            code, out, err = _run_cli([*fbase, "setup", "check"])
            self.assertEqual(code, EXIT_OK, err)
            self.assertTrue(_parse_json(out)["up_to_date"])


if __name__ == "__main__":
    unittest.main()
