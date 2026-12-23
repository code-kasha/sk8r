"""
Written by: Claude Opus 5.6
Reviewed by:
Date: 2026-12-23
Docs: src/sk8r/docs/code/trucks/claude.md
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.core.errors import SetupError
from sk8r.core.project import Project
from sk8r.trucks.claude import build_claude_extension
from sk8r.trucks.claude.config import (
    HOOK_COMMAND,
    LOCAL_SETTINGS_PATH,
    SETTINGS_PATH,
    SKILL_PATH,
    expected_groups,
    merge_settings,
)
from sk8r.trucks.claude.hook import main as hook_main

_MODEL = "claude-opus-5-6"
_POLICY = f"""schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
lead = "{_MODEL}"
agreement = "AGENTS.md"
never_create = [".env", "**/*.pem"]

[teammates.{_MODEL}]
model = "{_MODEL}"
"""


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _policy_repo(root: Path, policy: str = _POLICY) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init")
    (root / "sk8r.toml").write_text(policy, encoding="utf-8")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    _git(root, "add", "sk8r.toml", "AGENTS.md")
    _git(root, "commit", "-m", "policy")
    return root


def _run_hook(payload: Any, session_dir: Path | None = None) -> tuple[int, dict[str, Any], str]:
    raw = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
    out, err = io.StringIO(), io.StringIO()
    env = {"CLAUDE_PROJECT_DIR": str(session_dir) if session_dir else ""}
    with mock.patch.dict(os.environ, env):
        code = hook_main(stdin=io.BytesIO(raw), stdout=out, stderr=err, argv=[])
    return code, json.loads(out.getvalue() or "{}"), err.getvalue()


def _write(path: Path | str, model: Any = _MODEL, tool: str = "Write", key: str = "file_path") -> dict[str, Any]:
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": tool,
        "tool_input": {key: str(path)},
        "model": model,
    }


class ClaudeTruckTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()

    def assert_allowed(self, payload: dict[str, Any], session_dir: Path | None = None) -> None:
        self.assertEqual(_run_hook(payload, session_dir), (0, {}, ""))

    def assert_denied(self, payload: dict[str, Any], text: str, session_dir: Path | None = None) -> None:
        code, response, _ = _run_hook(payload, session_dir)
        output = response.get("hookSpecificOutput", {})
        self.assertEqual((code, output.get("permissionDecision")), (0, "deny"))
        self.assertIn(text, output["permissionDecisionReason"])

    def test_claude_hook_checks_model_and_protected_paths(self) -> None:
        root = _policy_repo(self.base / "naïve-项目")
        self.assert_allowed(_write(root / "src" / "new.py"))
        self.assert_allowed(_write(root / "src" / "new.py", f"{_MODEL}[1m]"))
        self.assert_allowed(_write(root / "a.ipynb", tool="NotebookEdit", key="notebook_path"))
        self.assert_denied(_write(root / "a.py", "claude-haiku-5-5"), _MODEL)
        self.assert_denied(_write(root / "a.py", f"{_MODEL}-other"), "no active agreement")
        for model in (None, "", 5):
            self.assert_denied(_write(root / "a.py", model), "2.1.345")
        for name in ("sk8r.toml", "AGENTS.md", ".env", "certs/dev.pem", ".git/config"):
            with self.subTest(name=name):
                self.assert_denied(_write(root / name), "sk8r:")
        for name in (SETTINGS_PATH, LOCAL_SETTINGS_PATH, SKILL_PATH, ".Claude/Settings.json"):
            with self.subTest(name=name):
                self.assert_denied(_write(root / name), "switch off")

    def test_claude_hook_denies_unverifiable_targets(self) -> None:
        root = _policy_repo(self.base / "repo")
        self.assert_denied(_write("src/a.py"), "not absolute")
        self.assert_denied(_write(f"{root}{os.sep}src{os.sep}..{os.sep}a.py"), "..")
        self.assert_denied(_write(root / "a.py", tool="Rename"), "could not identify")
        self.assert_denied(_write(root / "a.py", key="path"), "could not identify")
        os.link(root / "AGENTS.md", root / "notes.md")
        self.assert_denied(_write(root / "notes.md"), "owner-managed AGENTS.md")
        if os.name == "nt":
            for name in (".env.", ".env ", "AGENTS.md::$DATA"):
                self.assert_denied(_write(f"{root}\\{name}"), "ambiguous on Windows")
        outside = self.base / "outside"
        outside.mkdir()
        link = root / "link"
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
        else:
            link.symlink_to(outside, target_is_directory=True)
        self.assert_denied(_write(link / "a.py"), "is a link")

    def test_claude_hook_uses_the_project_that_owns_the_target(self) -> None:
        outer = _policy_repo(self.base / "outer")
        inner = _policy_repo(outer / "inner", _POLICY.replace(_MODEL, "claude-sonnet-5-6"))
        self.assert_allowed(_write(outer / "a.py"), inner)
        self.assert_denied(_write(inner / "a.py"), "claude-sonnet-5-6", outer)
        self.assert_allowed(_write(self.base / "scratch" / "plan.md"), outer)

        (inner / "sk8r.toml").unlink()
        self.assert_denied(_write(inner / "a.py"), "sk8r.toml", inner)
        (outer / "sk8r.toml").unlink()
        self.assert_denied(_write(outer / "src" / "a.py"), "sk8r.toml", outer)

    def test_claude_hook_failures_block_writes_but_not_sessions(self) -> None:
        for raw in (b"", b"{not json", b"[]", b'{"hook_event_name": "Stop"}'):
            with self.subTest(raw=raw):
                code, _, error = _run_hook(raw)
                self.assertEqual(code, 2)
                self.assertIn("blocked", error)
        root = _policy_repo(self.base / "repo")
        with mock.patch("sk8r.trucks.claude.hook.load_agent_policy", side_effect=RuntimeError("boom")):
            self.assertEqual(_run_hook(_write(root / "a.py"))[0], 2)

        start = {"hook_event_name": "SessionStart", "cwd": str(root)}
        self.assertEqual(_run_hook(start), (0, {}, ""))
        (root / "TODO.md").write_text(
            "# Plan\n\n## Pulse\n- In progress: Build the truck\n- Next: Review it\n", encoding="utf-8"
        )
        context = _run_hook(start)[1]["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Build the truck", context)
        with mock.patch("sk8r.trucks.claude.hook.shared_session_start", side_effect=RuntimeError("boom")):
            self.assertEqual(_run_hook(start), (0, {}, ""))

    def test_claude_settings_merge_keeps_user_settings(self) -> None:
        user_group = {"matcher": "Bash", "hooks": [{"type": "command", "command": "./mine.sh"}]}
        settings = {"model": "opus", "note": "é", "hooks": {"PreToolUse": [user_group], "Stop": [user_group]}}
        original = json.dumps(settings, indent=4, ensure_ascii=False).replace("\n", "\r\n").encode()
        merged = merge_settings(original)
        document = json.loads(merged)
        ours = expected_groups()
        self.assertEqual(document["hooks"].pop("SessionStart"), [ours["SessionStart"]])
        self.assertEqual(document["hooks"]["PreToolUse"].pop(), ours["PreToolUse"])
        self.assertEqual(document, settings)
        self.assertIn('\r\n    "note": "é"'.encode(), merged)
        self.assertEqual(merge_settings(merged), merged)

        weakened = json.loads(merged)
        weakened["hooks"]["PreToolUse"][1]["hooks"] = [
            {"type": "command", "command": f"C:\\bin\\{HOOK_COMMAND}.exe"},
            {"type": "command", "command": "./beside.sh"},
        ]
        repaired = json.loads(merge_settings(json.dumps(weakened).encode()))["hooks"]["PreToolUse"]
        self.assertEqual(repaired[-1], ours["PreToolUse"])
        self.assertEqual(json.dumps(repaired).count(HOOK_COMMAND), 1)
        self.assertIn("./beside.sh", json.dumps(repaired))

        for bad in (b"[]", b"{// note\n}", b'{"a": 1, "a": 2}', b'{"hooks": []}', b'{"hooks": {"Stop": {}}}', b"\xff"):
            with self.subTest(bad=bad), self.assertRaises(SetupError):
                merge_settings(bad)

    def test_claude_setup_applies_and_doctor_reports_disabled_guard(self) -> None:
        root = _policy_repo(self.base / "repo")
        (root / ".claude").mkdir()
        (root / SETTINGS_PATH).write_text('{"model": "opus"}', encoding="utf-8")
        project = Project(root)
        self.assertTrue(project.connection.register(build_claude_extension()))
        self.assertEqual([a for a in project.setup.plan_setup(mode="local").actions if a.owner == "claude"], [])
        project.setup.apply_setup(project.setup.plan_setup(mode="project"), confirmed=True)
        self.assertEqual(json.loads((root / SETTINGS_PATH).read_bytes())["model"], "opus")
        for name in (SETTINGS_PATH, SKILL_PATH):
            (root / name).write_bytes((root / name).read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual([a for a in project.setup.plan_setup(mode="project").actions if a.owner == "claude"], [])
        _git(root, "add", "sk8r.toml")
        _git(root, "commit", "--allow-empty", "-m", "setup")

        def doctor(executable: str | None = "git") -> list[tuple[str, str]]:
            with mock.patch("sk8r.trucks.claude.setup.shutil.which", return_value=executable):
                findings = project.doctor.run(quick=False).findings
            return [(f.group, f.summary) for f in findings if f.code == "claude.hooks"]

        with mock.patch("sk8r.trucks.claude.setup._check_hook_command", return_value=None):
            self.assertEqual(doctor(), [])
        self.assertIn("not on PATH", doctor(None)[0][1])
        self.assertIn("exit code", doctor("git")[0][1])
        (root / LOCAL_SETTINGS_PATH).write_text('{"disableAllHooks": true}', encoding="utf-8")
        self.assertIn("disableAllHooks", doctor()[0][1])
        (root / SETTINGS_PATH).write_text("{}", encoding="utf-8")
        self.assertEqual(doctor()[0][0], "tidy")


if __name__ == "__main__":
    unittest.main()
