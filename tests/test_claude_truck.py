"""
Written by: Claude Opus 5.6, Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: GPT-6.3 Astra, Gemini Helium (High), Gemini Helium (Medium), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-30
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
from sk8r.handoff import open_handoff_service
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


def _run_hook(payload: Any, session_dir: Path | str | None = None) -> tuple[int, dict[str, Any], str]:
    raw = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
    out, err = io.StringIO(), io.StringIO()
    env = {"CLAUDE_PROJECT_DIR": str(session_dir or "")}
    with mock.patch.dict(os.environ, env):
        code = hook_main(stdin=io.BytesIO(raw), stdout=out, stderr=err, argv=[])
    return code, json.loads(out.getvalue() or "{}"), err.getvalue()


def _write(path: Path | str, model: Any = _MODEL, tool: str = "Write", key: str = "file_path") -> dict[str, Any]:
    return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {key: str(path)}, "model": model}


def _link_dir(link: Path, destination: Path) -> None:
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(destination)], check=True, capture_output=True)
    else:
        link.symlink_to(destination, target_is_directory=True)


class ClaudeTruckTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()

    def assert_allowed(self, payload: dict[str, Any], session_dir: Path | None = None) -> None:
        self.assertEqual(_run_hook(payload, session_dir), (0, {}, ""))

    def assert_denied(
        self, payload: dict[str, Any], text: str, session_dir: Path | str | None = None
    ) -> None:
        code, response, _ = _run_hook(payload, session_dir)
        output = response.get("hookSpecificOutput", {})
        self.assertEqual((code, output.get("permissionDecision")), (0, "deny"))
        self.assertIn(text, output["permissionDecisionReason"])

    def test_claude_hook_checks_model_and_protected_paths(self) -> None:
        root = _policy_repo(self.base / "naïve-项目")
        self.assert_allowed(_write(root / "src" / "new.py"))
        self.assert_allowed(_write(root / "src" / "new.py", f"{_MODEL}[1m]"))
        self.assert_allowed(_write(root / "a.ipynb", tool="NotebookEdit", key="notebook_path"))
        self.assert_denied(_write(root / "a.py", "claude-haiku-5-5"), "Only the owner can add it")
        for suffix in ("-other", "[]", "[unknown]"):
            self.assert_denied(_write(root / "a.py", f"{_MODEL}{suffix}"), "active teammate")
        for model in (None, "", 5):
            self.assert_denied(_write(root / "a.py", model), "which model is running")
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
        self.assert_denied(_write(root / "notes.md"), "Only the owner edits")
        if os.name == "nt":
            for name in (".env.", ".env ", "AGENTS.md::$DATA"):
                self.assert_denied(_write(f"{root}\\{name}"), "ambiguous on Windows")
        outside = self.base / "outside"
        outside.mkdir()
        _link_dir(root / "link", outside)
        self.assert_denied(_write(root / "link" / "a.py"), "is a link")

    def test_claude_hook_protects_guard_files_behind_links(self) -> None:
        root = _policy_repo(self.base / "repo")
        other = _policy_repo(self.base / "other")
        (root / SKILL_PATH).parent.mkdir(parents=True)
        for index, name in enumerate((SETTINGS_PATH, LOCAL_SETTINGS_PATH, SKILL_PATH)):
            with self.subTest(name=name):
                (root / name).write_text("{}", encoding="utf-8")
                for folder in (root, other, self.base):
                    os.link(root / name, folder / f"alias{index}")
                self.assert_denied(_write(root / f"alias{index}"), "switch off", root)
                self.assert_denied(_write(other / f"alias{index}"), "is a link to", root)
                self.assert_denied(_write(self.base / f"alias{index}"), "is a link to", root)
        _link_dir(root / "joined", other)
        self.assert_denied(_write(root / "joined" / "settings.json"), "is a link", root)
        self.assert_allowed(_write(self.base / "other" / "a.py"), root)

    def test_claude_hook_uses_the_project_that_owns_the_target(self) -> None:
        outer = _policy_repo(self.base / "outer")
        inner = _policy_repo(outer / "inner", _POLICY.replace(_MODEL, "claude-sonnet-5-6"))
        self.assert_allowed(_write(outer / "a.py"), inner)
        self.assert_denied(_write(inner / "a.py"), "Only the owner can add it", outer)
        self.assert_allowed(_write(self.base / "scratch" / "plan.md"), outer)

        (inner / "src").mkdir()
        (inner / "sk8r.toml").unlink()
        for session_dir in (inner, inner / "src"):
            for name in ("a.py", "src/a.py", SETTINGS_PATH):
                self.assert_denied(_write(inner / name), "sk8r.toml is missing", session_dir)
        no_session = {**_write(inner / "a.py"), "cwd": str(inner / "src")}
        for blank in ("", "  "):
            self.assert_denied(no_session, "sk8r.toml is missing", blank)
        if os.name == "nt":
            self.assert_denied(_write(inner / "a.py"), "is missing", Path(f"\\\\?\\{inner}"))
            self.assert_allowed(_write(f"\\\\?\\{outer}\\a.py"), Path(f"\\\\?\\{outer}"))
            self.assert_allowed(_write(f"//?/{outer.as_posix()}/a.py"), outer)
            for prefix in ("\\\\.\\", "//./"):
                self.assert_denied(_write(f"{prefix}{outer}\\a.py"), "device path")

    def test_claude_hook_failures_block_writes_but_not_sessions(self) -> None:
        for raw in (b"", b"{not json", b"[]", b'{"hook_event_name": "Stop"}'):
            with self.subTest(raw=raw):
                code, _, error = _run_hook(raw)
                self.assertEqual(code, 2)
                self.assertIn("blocked", error)
        root = _policy_repo(self.base / "repo")
        for event in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
            for tool in ("Bash", "PowerShell"):
                shell = {"hook_event_name": event, "tool_name": tool, "tool_input": {"command": "rm a"}, "cwd": str(root)}
                self.assertEqual(_run_hook(shell, root), (0, {}, ""))
        with mock.patch("sk8r.trucks.shared.writes.load_agent_policy", side_effect=RuntimeError("boom")):
            self.assertEqual(_run_hook(_write(root / "a.py"))[0], 2)

        start = {"hook_event_name": "SessionStart", "cwd": str(root)}
        self.assertEqual(_run_hook(start)[1]["hookSpecificOutput"]["additionalContext"], "The sk8r guard ran at chat startup.")
        (root / "TODO.md").write_text(
            "# Plan\n\n## Pulse\n- In progress: Build the truck\n- Next: Review it\n", encoding="utf-8"
        )
        open_handoff_service(Project(root)).create(
            from_actor=_MODEL, summary="Review it", next_steps=("Run tests",)
        )
        context = _run_hook(start)[1]["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Build the truck", context)
        self.assertIn("1 open handoff", context)
        with mock.patch("sk8r.trucks.shared.session_notes.session_summary", side_effect=RuntimeError("boom")):
            self.assertEqual(_run_hook(start), (0, {}, ""))

    def test_claude_settings_merge_keeps_user_settings(self) -> None:
        user_group = {"matcher": "Bash", "hooks": [{"type": "command", "command": "./mine.sh"}]}
        settings = {"model": "opus", "note": "é", "hooks": {"PreToolUse": [user_group], "Stop": [user_group]}}
        original = json.dumps(settings, indent=4, ensure_ascii=False).replace("\n", "\r\n").encode()
        merged = merge_settings(original)
        document = json.loads(merged)
        ours = expected_groups()
        self.assertEqual(document["hooks"].pop("SessionStart"), ours["SessionStart"])
        self.assertEqual(document["hooks"].pop("PostToolUse"), ours["PostToolUse"])
        self.assertEqual(document["hooks"].pop("PostToolUseFailure"), ours["PostToolUseFailure"])
        n_pre = len(ours["PreToolUse"])
        self.assertEqual(document["hooks"]["PreToolUse"][-n_pre:], ours["PreToolUse"])
        del document["hooks"]["PreToolUse"][-n_pre:]
        self.assertEqual(document, settings)
        self.assertIn('\r\n    "note": "é"'.encode(), merged)
        self.assertEqual(merge_settings(merged), merged)

        executable = f"{HOOK_COMMAND}.exe"
        weakened = json.loads(merged)
        weakened["hooks"]["PreToolUse"][1]["hooks"] = [
            {"type": "command", "command": f"C:\\bin\\{executable.upper() if os.name == 'nt' else executable}"},
            {"type": "command", "command": "./beside.sh"},
        ]
        repaired = json.loads(merge_settings(json.dumps(weakened).encode()))["hooks"]["PreToolUse"]
        self.assertEqual(repaired[-n_pre:], ours["PreToolUse"])
        expected_count = sum(len(group["hooks"]) for group in ours["PreToolUse"])
        self.assertEqual(json.dumps(repaired).lower().count(HOOK_COMMAND), expected_count)
        self.assertIn("./beside.sh", json.dumps(repaired))

        lookalikes = [
            {"type": "command", "command": f"python ./audit.py --check ./bin/{HOOK_COMMAND}"},
            {"type": "command", "command": f'echo "{HOOK_COMMAND}"'},
            {"type": "command", "command": "node", "args": [HOOK_COMMAND]},
            {"type": "prompt", "prompt": "check", "command": HOOK_COMMAND},
        ]
        kept = json.loads(merge_settings(json.dumps({"hooks": {"Stop": [{"hooks": lookalikes}]}}).encode()))
        self.assertEqual(kept["hooks"]["Stop"], [{"hooks": lookalikes}])
        self.assertIn(b'"ratio": 0.5', merge_settings(b'{"ratio": 0.5}'))

        numbers = (b'{"a": 1e400}', b'{"a": 1e-400}', b'{"a": 0.12345678901234567890}', b'{"a": "\\ud800"}')
        for bad in (*numbers, b"[]", b"{// note\n}", b'{"a": 1, "a": 2}', b'{"hooks": []}', b'{"hooks": {"Stop": {}}}', b"\xff"):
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
            with mock.patch("sk8r.trucks.shared.project_files.find_program", return_value=executable):
                findings = project.doctor.run(quick=False).findings
            return [(f.group, f.summary) for f in findings if f.code == "claude.hooks"]

        with mock.patch("sk8r.trucks.claude.ClaudeTruck._check_program", return_value=None):
            self.assertEqual(doctor(), [])
        self.assertIn("not on PATH", doctor(None)[0][1])
        self.assertIn("exit code", doctor("git")[0][1])
        (root / LOCAL_SETTINGS_PATH).write_text('{"disableAllHooks": true}', encoding="utf-8")
        self.assertIn("disableAllHooks", doctor()[0][1])
        installed = (root / SETTINGS_PATH).read_text(encoding="utf-8")
        weakened = installed.replace('"onFailure": "block"', '"async": true')
        (root / SETTINGS_PATH).write_text(weakened, encoding="utf-8")
        self.assertEqual(doctor()[0][0], "broken")
        (root / LOCAL_SETTINGS_PATH).write_text("{oops", encoding="utf-8")
        self.assertIn(f"{LOCAL_SETTINGS_PATH} is not usable JSON", doctor()[0][1])
        (root / LOCAL_SETTINGS_PATH).unlink()
        group, summary = doctor()[0]
        self.assertEqual(group, "broken")
        self.assertIn("changed or removed", summary)
        shared = json.loads(installed)
        shared["hooks"]["PreToolUse"][0]["hooks"].append({"type": "command", "command": "./audit.sh"})
        (root / SETTINGS_PATH).write_text(json.dumps(shared), encoding="utf-8")
        with mock.patch("sk8r.trucks.claude.ClaudeTruck._check_program", return_value=None):
            self.assertEqual(doctor(), [])
        (root / SETTINGS_PATH).write_text(installed, encoding="utf-8")
        (root / SKILL_PATH).unlink()
        self.assertIn("not on PATH", doctor(None)[0][1])
        with mock.patch("sk8r.trucks.claude.ClaudeTruck._check_program", return_value=None):
            self.assertEqual(doctor()[0][0], "tidy")
        (root / SETTINGS_PATH).write_text("{}", encoding="utf-8")
        self.assertEqual(doctor()[0][0], "tidy")


if __name__ == "__main__":
    unittest.main()
