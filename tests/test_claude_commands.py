"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-25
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

from sk8r.core.project import Project
from sk8r.trucks.claude import build_claude_extension
from sk8r.trucks.claude.config import (
    _LEGACY_0_6_BASH_FILTERS,
    _LEGACY_0_6_POWERSHELL_FILTERS,
    BASH_COMMAND_FILTERS,
    HOOK_COMMAND,
    HOOK_TIMEOUT_SECONDS,
    POWERSHELL_COMMAND_FILTERS,
    SETTINGS_PATH,
    WRITE_TOOL_MATCHER,
    _groups_for_filters,
    expected_groups,
    guard_state,
    merge_settings,
)
from sk8r.trucks.claude.hook import main as hook_main

_MODEL = "claude-opus-5-6"
_POLICY = f"""schema_version = 1
[agents]
lead = "{_MODEL}"
agreement = "AGENTS.md"
[teammates.{_MODEL}]
model = "{_MODEL}"
"""


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _policy_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    (root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    (root / "build").mkdir()
    _git(root, "add", "sk8r.toml", "AGENTS.md")
    _git(root, "commit", "-q", "-m", "policy")
    return root


def _run_hook(payload: dict[str, Any], session_dir: Path | str | None = None) -> tuple[int, dict[str, Any], str]:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    out, err = io.StringIO(), io.StringIO()
    env = {"CLAUDE_PROJECT_DIR": str(session_dir or "")}
    with mock.patch.dict(os.environ, env):
        code = hook_main(stdin=io.BytesIO(raw), stdout=out, stderr=err, argv=[])
    return code, json.loads(out.getvalue() or "{}"), err.getvalue()


class ClaudeCommandsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = _policy_repo(self.base / "repo")

    def _denies(self, command: str) -> bool:
        payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": command},
            "cwd": str(self.repo),
        }
        code, answer, _ = _run_hook(payload, self.repo)
        self.assertEqual(code, 0)
        return answer.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"

    def test_commands_protect_the_same_paths_as_edits(self) -> None:
        guarded = (
            ".opencode/plugin/sk8r.js",
            ".opencode/plugins/other.js",
            "packages/app/opencode.json",
            ".codex/other.toml",
            ".claude/skills/sk8r/extra.md",
            ".agents/plugins/sk8r/extra.json",
        )
        for name in (*guarded, "packages/app/other.json", ".claude/commands/a.md"):
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n", encoding="utf-8")
        for name in guarded:
            folder, _, file = name.rpartition("/")
            for command in (f"rm {name}", f"mv {name} build/", f"mv build/x {name}", f"rm {folder}/{file[:3]}*"):
                with self.subTest(command=command):
                    self.assertTrue(self._denies(command))
        self.assertTrue(self._denies("rm packages/*/open*"))
        for command in ("rm packages/app/other.json", "rm packages/*/oth*", "rm .claude/commands/*", "rm -rf build"):
            with self.subTest(command=command):
                self.assertFalse(self._denies(command))

    def test_commands_protect_the_guard_files_of_every_tool(self) -> None:
        for name in (".codex/hooks.json", ".opencode/plugins/sk8r.js", ".agents/plugins/sk8r/hooks.json"):
            path = self.repo / name
            path.parent.mkdir(parents=True)
            path.write_text("{}\n", encoding="utf-8")
            for command in (f"rm {name}", f"rm -rf {name.split('/')[0]}", f"rm {path.parent.as_posix()}/*"):
                with self.subTest(command=command):
                    self.assertTrue(self._denies(command))

    def test_pre_tool_use_checks_commands_without_git(self) -> None:
        allow_payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "rm -rf build"},
            "cwd": str(self.repo),
        }
        with mock.patch("sk8r.core.git.runner.subprocess.run") as git_run:
            self.assertEqual(_run_hook(allow_payload, self.repo), (0, {}, ""))
            git_run.assert_not_called()

        deny_payload = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "rm -rf .git"},
            "cwd": str(self.repo),
        }
        code, response, _ = _run_hook(deny_payload, self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(response["hookSpecificOutput"]["permissionDecision"], "deny")

        ps_unclear = {
            "hook_event_name": "PreToolUse",
            "tool_name": "PowerShell",
            "tool_input": {"command": "Remove-Item $unknown"},
            "cwd": str(self.repo),
        }
        code, response, _ = _run_hook(ps_unclear, self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(response["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("full, explicit path", response["hookSpecificOutput"]["permissionDecisionReason"])

    def test_post_tool_use_and_session_start_notices(self) -> None:
        start = {"hook_event_name": "SessionStart", "cwd": str(self.repo)}
        self.assertEqual(_run_hook(start, self.repo)[1]["hookSpecificOutput"]["additionalContext"], "The sk8r guard ran at chat startup.")

        post = {
            "hook_event_name": "PostToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "echo ok"},
            "cwd": str(self.repo),
        }
        self.assertEqual(_run_hook(post, self.repo), (0, {}, ""))

        (self.repo / "AGENTS.md").write_text("# Edited\n", encoding="utf-8")
        code, _, err = _run_hook(post, self.repo)
        self.assertEqual(code, 2)
        self.assertIn("AGENTS.md", err)
        self.assertIn("Tell the user", err)

        post_fail = {**post, "hook_event_name": "PostToolUseFailure"}
        (self.repo / "sk8r.toml").write_text(_POLICY + "\n# note\n", encoding="utf-8")
        code, _, err = _run_hook(post_fail, self.repo)
        self.assertEqual(code, 2)
        self.assertIn("sk8r.toml", err)

        with mock.patch("sk8r.trucks.shared.rule_watch.check_rule_changes", side_effect=RuntimeError("boom")):
            self.assertEqual(_run_hook(post, self.repo), (0, {}, ""))

        code, response, _ = _run_hook(start, self.repo)
        self.assertEqual(code, 0)
        ctx = response["hookSpecificOutput"]["additionalContext"]
        self.assertIn("sk8r.toml", ctx)
        self.assertIn("AGENTS.md", ctx)

    def test_legacy_upgrade_doctor_distinguishes_outdated_from_weakened_and_shows_promise(self) -> None:
        handler = {
            "type": "command",
            "command": HOOK_COMMAND,
            "args": [],
            "timeout": HOOK_TIMEOUT_SECONDS,
        }
        legacy = {
            "hooks": {
                "PreToolUse": [
                    {"matcher": "Bash", "hooks": [{"type": "command", "command": "./user.sh"}]},
                    {"matcher": WRITE_TOOL_MATCHER, "hooks": [{**handler, "onFailure": "block"}]},
                ],
                "SessionStart": [{"hooks": [dict(handler)]}],
            }
        }
        raw_legacy = json.dumps(legacy, indent=2).encode("utf-8")
        self.assertEqual(guard_state(raw_legacy), "outdated")

        upgraded = merge_settings(raw_legacy)
        self.assertEqual(guard_state(upgraded), "ready")
        parsed = json.loads(upgraded)
        self.assertEqual(parsed["hooks"]["PreToolUse"][0]["hooks"][0]["command"], "./user.sh")
        self.assertEqual(parsed["hooks"]["PreToolUse"][1:], expected_groups()["PreToolUse"])

        weakened = json.loads(upgraded)
        weakened["hooks"]["PreToolUse"][1]["hooks"][0].pop("onFailure")
        self.assertEqual(guard_state(json.dumps(weakened).encode("utf-8")), "weakened")

        missing_session = json.loads(upgraded)
        missing_session["hooks"].pop("SessionStart")
        self.assertEqual(guard_state(json.dumps(missing_session).encode("utf-8")), "weakened")

        (self.repo / ".claude").mkdir()
        (self.repo / SETTINGS_PATH).write_bytes(raw_legacy)
        project = Project(self.repo)
        self.assertTrue(project.connection.register(build_claude_extension()))
        with mock.patch("sk8r.trucks.claude.ClaudeTruck._check_program", return_value=None):
            findings = [f for f in project.doctor.run(quick=False).findings if f.code == "claude.hooks"]
        self.assertEqual(findings[0].group, "tidy")
        self.assertIn("older version", findings[0].summary)

        plan = project.setup.plan_setup(mode="project")
        preview = "\n".join(plan.preview_lines())
        self.assertIn("What the guard does:", preview)
        self.assertIn("What stays your responsibility:", preview)
        self.assertIn("helmet, not a wall", preview)

    def test_bash_filters_include_cmd_unlink_shred_and_session_reports_deleted_policy(self) -> None:
        for pattern in ("Bash(cmd *)", "Bash(unlink *)", "Bash(shred *)"):
            self.assertIn(pattern, BASH_COMMAND_FILTERS)
        (self.repo / "sk8r.toml").unlink()
        start = {"hook_event_name": "SessionStart", "cwd": str(self.repo)}
        code, response, _ = _run_hook(start, self.repo)
        self.assertEqual(code, 0)
        self.assertIn("sk8r.toml", response.get("hookSpecificOutput", {}).get("additionalContext", ""))

    def test_claude_filters_cover_git_rg_start_wrappers_and_upgrade_0_6_0(self) -> None:
        for pattern in (
            "Bash(git* rm *)", "Bash(git* mv *)", "Bash(git* worktree* remove *)",
            "Bash(git* submodule* foreach *)", "Bash(git* rebase* -*x*)", "Bash(git* rebase* --exec*)",
            "Bash(rg* --pre*)", "Bash(start *)", "Bash(sudo *)", "Bash(env *)", "Bash(xargs *)",
            "Bash(trap *)", "Bash(gh alias *)", "Bash(git* alias.*)", "Bash(find *-ok*)", "Bash(cmd.exe *)",
        ):
            self.assertIn(pattern, BASH_COMMAND_FILTERS)
        for pattern in (
            "PowerShell(git* rm *)", "PowerShell(git* mv *)", "PowerShell(git* worktree* remove *)",
            "PowerShell(git* submodule* foreach *)", "PowerShell(git* rebase* -*x*)",
            "PowerShell(git* rebase* --exec*)", "PowerShell(rg* --pre*)", "PowerShell(Start-Process *)",
            "PowerShell(start *)", "PowerShell(gh alias *)", "PowerShell(cmd.exe *)",
        ):
            self.assertIn(pattern, POWERSHELL_COMMAND_FILTERS)
        v060 = _groups_for_filters(_LEGACY_0_6_BASH_FILTERS, _LEGACY_0_6_POWERSHELL_FILTERS)
        raw_v060 = json.dumps({"hooks": v060}, indent=2).encode("utf-8")
        self.assertEqual(guard_state(raw_v060), "outdated")
        tampered = json.loads(raw_v060)
        tampered["hooks"]["PreToolUse"][1]["hooks"].pop()
        self.assertEqual(guard_state(json.dumps(tampered).encode("utf-8")), "weakened")
        upgraded = merge_settings(raw_v060)
        self.assertEqual(guard_state(upgraded), "ready")
        (self.repo / ".claude").mkdir()
        (self.repo / SETTINGS_PATH).write_bytes(raw_v060)
        project = Project(self.repo)
        self.assertTrue(project.connection.register(build_claude_extension()))
        with mock.patch("sk8r.trucks.claude.ClaudeTruck._check_program", return_value=None):
            findings = [f for f in project.doctor.run(quick=False).findings if f.code == "claude.hooks"]
        self.assertEqual(findings[0].group, "tidy")
        self.assertIn("older version", findings[0].summary)


if __name__ == "__main__":
    unittest.main()
