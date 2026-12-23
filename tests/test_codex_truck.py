"""
Written by: GPT-6.2 Sol
Reviewed by: GPT-6.3 Astra
Date: 2026-12-23
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sk8r.core.project import Project
from sk8r.core.setup.models import SetupContext
from sk8r.handoff import open_handoff_service
from sk8r.trucks.codex import build_codex_extension
from sk8r.trucks.codex.config import HOOK_COMMAND, HOOKS_PATH, SKILL_PATH
from sk8r.trucks.codex.hook import dispatch_hook_payload, main
from sk8r.trucks.codex.setup import check_codex_setup, plan_codex_setup

_POLICY = """schema_version = 1

[project]
name = "codec"
kind = "code"

[agents]
lead = "owner"
agreement = "AGENTS.md"
never_create = [".env", "**/*.pem"]

[teammates.owner]
model = "owner"

[teammates.codex]
model = "gpt-codex-test"
"""


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
        cwd=root,
        capture_output=True,
        check=True,
    )


def _init_policy(root: Path) -> None:
    _git(root, "init")
    (root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    _git(root, "add", "sk8r.toml", "AGENTS.md")
    _git(root, "commit", "--no-gpg-sign", "-m", "Commit policy")


def _patch(cwd: Path, *hunks: str, model: str | None = "gpt-codex-test") -> dict[str, object]:
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": "apply_patch",
        "model": model,
        "cwd": str(cwd),
        "tool_input": {"command": "\n".join(("*** Begin Patch", *hunks, "*** End Patch"))},
    }


class CodexTruckTests(unittest.TestCase):
    def test_setup_retains_existing_hooks_and_doctor_reports_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy(root)
            project = Project(root, user_data={})
            self.assertTrue(project.connection.register(build_codex_extension()))
            self.assertEqual(project.connection.run_command("codex-info", ())["truck"], "codex")

            hooks_path = root / HOOKS_PATH
            hooks_path.parent.mkdir()
            existing = {
                "description": "Team hooks",
                "hooks": {
                    "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "team-check"}]}],
                    "Stop": [{"hooks": [{"type": "command", "command": "team-stop"}]}],
                },
            }
            hooks_path.write_text(json.dumps(existing, separators=(",", ":")), encoding="utf-8")

            self.assertEqual(plan_codex_setup(SetupContext(root, project.state_dir, mode="local")), [])
            plan = project.setup.plan_setup(mode="project")
            self.assertFalse(plan.failures)
            self.assertEqual(
                {action.relative_path for action in plan.actions if action.owner == "codex"},
                {HOOKS_PATH, SKILL_PATH},
            )
            project.setup.apply_setup(plan, confirmed=True)
            installed = hooks_path.read_bytes()
            config = json.loads(installed)
            self.assertEqual(config["description"], existing["description"])
            self.assertEqual(config["hooks"]["PreToolUse"][:1], existing["hooks"]["PreToolUse"])
            self.assertEqual(config["hooks"]["Stop"], existing["hooks"]["Stop"])
            self.assertEqual(config["hooks"]["PreToolUse"][1]["matcher"], "^apply_patch$")
            self.assertTrue((root / SKILL_PATH).is_file())
            second_plan = project.setup.plan_setup(mode="project")
            self.assertFalse([action for action in second_plan.actions if action.owner == "codex"])
            self.assertEqual(hooks_path.read_bytes(), installed)

            _git(root, "add", "sk8r.toml")
            _git(root, "commit", "--no-gpg-sign", "--allow-empty", "-m", "Confirm setup policy")
            with mock.patch("sk8r.trucks.codex.setup.shutil.which", return_value=HOOK_COMMAND):
                self.assertEqual(check_codex_setup({"project_root": root}), {"status": "ok"})
            config["hooks"]["PreToolUse"][1]["matcher"] = "^wrong-tool$"
            hooks_path.write_text(json.dumps(config), encoding="utf-8")
            self.assertEqual(check_codex_setup({"project_root": root})["status"], "broken")
            conflicted = project.setup.plan_setup(mode="project")
            self.assertEqual([failure.owner for failure in conflicted.failures], ["codex"])
            self.assertFalse([action for action in conflicted.actions if action.owner == "codex"])

    def test_setup_rejects_a_merge_that_exceeds_its_read_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = Project(root, user_data={})
            self.assertTrue(project.connection.register(build_codex_extension()))
            hooks_path = root / HOOKS_PATH
            hooks_path.parent.mkdir()
            hooks_path.write_text(
                json.dumps({"description": "\u00e9" * 200_000}, ensure_ascii=False), encoding="utf-8"
            )
            plan = project.setup.plan_setup(mode="project")
            self.assertEqual([failure.owner for failure in plan.failures], ["codex"])
            self.assertIn("setup size limit", plan.failures[0].reason)
            self.assertFalse([action for action in plan.actions if action.owner == "codex"])

    def test_patch_checks_all_files_and_both_sides_of_moves(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy(root)
            subdir = root / "src"
            subdir.mkdir()
            cases = (
                (_patch(subdir, "*** Add File: app.py", "+hello"), None),
                (_patch(root, "*** Delete File: old.py"), None),
                (_patch(root, "*** Update File: old.py", "*** Move to: new.py"), None),
                (_patch(root, "*** Add File: ok.py", "+ok", "  *** Delete File: AGENTS.md"), "AGENTS.md"),
                (_patch(root, "*** Update File: app.py", "*** Move to: .env"), "never_create"),
                (_patch(root, "*** Update File: sk8r.toml", "*** Move to: old.toml"), "owner-managed"),
                (_patch(root, f"*** Delete File: {HOOKS_PATH}"), "managed Codex configuration"),
                (_patch(root, "*** Add File: app.py", "+x", model=None), "active model slug"),
                (_patch(root, "*** Add File: app.py", "+x", model="unknown"), "active agreement"),
                (_patch(root, "*** Environment ID: remote", "*** Add File: app.py", "+x"), "directive"),
                (_patch(root, "*** Add File: ../elsewhere.py", "+x"), ".."),
            )
            for payload, expected in cases:
                with self.subTest(payload=payload):
                    result = dispatch_hook_payload(payload)
                    if expected is None:
                        self.assertEqual(result, {})
                    else:
                        deny = result["hookSpecificOutput"]
                        self.assertEqual(deny["permissionDecision"], "deny")
                        self.assertIn(expected, deny["permissionDecisionReason"])

            (root / "AGENTS.md").write_text("Uncommitted changes", encoding="utf-8")
            result = dispatch_hook_payload(_patch(root, "*** Add File: app.py", "+hello"))
            self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_patch_refuses_file_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy(root)
            alias = root / "alias.md"
            os.link(root / "AGENTS.md", alias)
            result = dispatch_hook_payload(_patch(root, "*** Delete File: alias.md"))
            self.assertIn("hard links", result["hookSpecificOutput"]["permissionDecisionReason"])
            with mock.patch("sk8r.core.paths.inspect_link_state", return_value=True):
                result = dispatch_hook_payload(_patch(root, "*** Add File: linked/file.md", "+hello"))
            self.assertIn("link", result["hookSpecificOutput"]["permissionDecisionReason"])

    def test_session_context_is_read_only_and_main_blocks_malformed_input(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy(root)
            (root / "TODO.md").write_text("# Plan\n\n## Pulse\n- Next: Check the build\n", encoding="utf-8")
            project = Project(root, user_data={})
            open_handoff_service(project).create(
                from_actor="owner", summary="The build is ready", next_steps=("Check the build",)
            )
            state_before = sorted(project.state_dir.rglob("*"))
            output = io.StringIO()
            payload = {"hook_event_name": "SessionStart", "cwd": str(root)}
            self.assertEqual(main(io.StringIO(json.dumps(payload)), output, []), 0)
            context = json.loads(output.getvalue())["hookSpecificOutput"]["additionalContext"]
            self.assertIn("Check the build", context)
            self.assertIn("1 open handoff", context)
            self.assertEqual(sorted(project.state_dir.rglob("*")), state_before)

        errors = io.StringIO()
        self.assertEqual(main(io.StringIO("{"), io.StringIO(), [], errors), 2)
        self.assertIn("could not check", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
