"""
Written by: GPT-6.2 Sol, Claude Opus 5.6, Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), GPT-6.3 Astra
Date: 2026-12-31
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.core.errors import SetupError
from sk8r.core.project import Project
from sk8r.core.setup.models import SetupContext
from sk8r.trucks.codex import CodexTruck, build_codex_extension
from sk8r.trucks.codex.config import (
    CONFIG_PATH,
    HOOK_COMMAND,
    HOOKS_PATH,
    SKILL_PATH,
    expected_groups,
    hooks_state,
    merge_hooks,
)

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


def _doctor(root: Path) -> dict[str, Any]:
    return CodexTruck().check_setup({"project_root": root})


class CodexSetupTests(unittest.TestCase):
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

            self.assertEqual(CodexTruck().plan_setup(SetupContext(root, project.state_dir, mode="local")), [])
            plan = project.setup.plan_setup(mode="project")
            self.assertFalse(plan.failures)
            self.assertIn("/hooks", str(plan.actions))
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
            self.assertEqual(config["hooks"]["PreToolUse"][2]["matcher"], "^Bash$")
            self.assertEqual(config["hooks"]["PostToolUse"][0]["matcher"], "^Bash$")
            self.assertTrue(config["hooks"]["PostToolUse"][0]["hooks"][0]["async"])
            self.assertTrue((root / SKILL_PATH).is_file())
            second_plan = project.setup.plan_setup(mode="project")
            self.assertFalse([action for action in second_plan.actions if action.owner == "codex"])
            self.assertEqual(hooks_path.read_bytes(), installed)

            _git(root, "add", "sk8r.toml")
            _git(root, "commit", "--no-gpg-sign", "--allow-empty", "-m", "Confirm setup policy")
            with mock.patch.object(CodexTruck, "_check_program", return_value=None):
                self.assertEqual(_doctor(root)["status"], "ok")
                skill = root / SKILL_PATH
                skill.write_bytes(skill.read_bytes().replace(b"\n", b"\r\n"))
                self.assertEqual(_doctor(root)["status"], "ok")
            plan = project.setup.plan_setup(mode="project")
            self.assertEqual((plan.failures, [a for a in plan.actions if a.owner == "codex"]), ((), []))
            config["hooks"]["PreToolUse"][1]["matcher"] = "^wrong-tool$"
            hooks_path.write_text(json.dumps(config), encoding="utf-8")
            self.assertEqual(_doctor(root)["status"], "broken")
            project.setup.apply_setup(project.setup.plan_setup(mode="project"), confirmed=True)
            self.assertEqual(hooks_path.read_bytes(), installed)

    def test_setup_updates_its_own_hooks_and_keeps_the_persons_formatting(self) -> None:
        mine = {"type": "command", "command": "team-check"}
        document = {"note": "café", "hooks": {**expected_groups(), "Stop": [{"hooks": [mine]}]}}
        document["hooks"]["PreToolUse"][0]["hooks"] = [{"type": "command", "command": HOOK_COMMAND, "timeout": 10}, mine]
        older = json.dumps(document, indent=4, ensure_ascii=False).replace("\n", "\r\n").encode()
        self.assertEqual(hooks_state(older), "outdated")
        merged = merge_hooks(older)
        self.assertEqual(hooks_state(merged), "ready")
        self.assertEqual(merge_hooks(merged), merged)
        self.assertIn('\r\n    "note": "café"'.encode(), merged)
        hooks = json.loads(merged)["hooks"]
        self.assertEqual(hooks["Stop"], [{"hooks": [mine]}])
        self.assertEqual(hooks["PreToolUse"][0]["hooks"], [mine])
        self.assertEqual(hooks["PreToolUse"][1:], expected_groups()["PreToolUse"])
        elsewhere = [{"command": f"{folder}{HOOK_COMMAND}"} for folder in ("/no/such/place/", "./")]
        for change in ({"timeout": 0}, {"timeout": "x"}, {"async": True}, *elsewhere):
            broken = expected_groups()
            broken["PreToolUse"][0]["hooks"][0].update(change)
            with self.subTest(change=change):
                self.assertEqual(hooks_state(json.dumps({"hooks": broken}).encode()), "changed")
        for extra in ("handler", "group"):
            broken = expected_groups()
            groups = broken["PreToolUse"]
            handler = {**groups[0]["hooks"][0], "async": True}
            if extra == "handler":
                groups[0]["hooks"].append(handler)
            else:
                groups.append({**groups[0], "hooks": [handler]})
            with self.subTest(extra=extra):
                self.assertEqual(hooks_state(json.dumps({"hooks": broken}).encode()), "changed")
        shared = {"type": "command", "command": "mine", "command_windows": HOOK_COMMAND}
        with self.assertRaisesRegex(SetupError, "another program"):
            merge_hooks(json.dumps({"hooks": {"PreToolUse": [{"hooks": [shared]}]}}).encode())

        v050 = expected_groups()
        v050["SessionStart"] = [
            {"matcher": "^(startup|resume|clear|fork)$", "hooks": [{"type": "command", "command": HOOK_COMMAND, "timeout": 15}]}
        ]
        self.assertEqual(hooks_state(json.dumps({"hooks": v050}).encode()), "outdated")
        for label, mutate in (
            ("matcher", lambda h: h["SessionStart"][0].update(matcher="^startup$")),
            ("timeout", lambda h: h["SessionStart"][0]["hooks"][0].update(timeout=10)),
            ("async", lambda h: h["SessionStart"][0]["hooks"][0].update({"async": True})),
            ("path", lambda h: h["SessionStart"][0]["hooks"][0].update(command=f"/bad/{HOOK_COMMAND}")),
            ("extra_handler", lambda h: h["SessionStart"][0]["hooks"].append(dict(h["SessionStart"][0]["hooks"][0]))),
            ("missing", lambda h: h.pop("SessionStart")),
            ("unexpected_event", lambda h: h.setdefault("Stop", [{"hooks": [dict(h["SessionStart"][0]["hooks"][0])]}])),
        ):
            broken = expected_groups()
            mutate(broken)
            with self.subTest(session_change=label):
                self.assertEqual(hooks_state(json.dumps({"hooks": broken}).encode()), "changed")

    def test_untitled_hooks_upgrade_and_modified_titles_need_review(self) -> None:
        groups = expected_groups()
        titles = [g["hooks"][0].pop("statusMessage") for items in groups.values() for g in items]
        self.assertEqual(len(set(titles)), 4)
        self.assertTrue(all(t.startswith("sk8r: ") for t in titles))
        raw = json.dumps({"hooks": groups}).encode()
        self.assertEqual(hooks_state(raw), "outdated")
        self.assertEqual(hooks_state(merge_hooks(raw)), "ready")
        for title in ("", None, "something else"):
            groups["PreToolUse"][0]["hooks"][0]["statusMessage"] = title
            self.assertEqual(hooks_state(json.dumps({"hooks": groups}).encode()), "changed")

    def test_invalid_json_types_disable_the_whole_codex_hook_file(self) -> None:
        for event, key, invalid in (("PostToolUse", "async", 1), ("SessionStart", "timeout", 15.0), ("PreToolUse", "statusMessage", True)):
            hooks = expected_groups()
            hooks[event][0]["hooks"][0][key] = invalid
            raw = json.dumps({"hooks": hooks}).encode()
            with self.subTest(event=event):
                self.assertEqual(hooks_state(raw), "changed")
                with self.assertRaisesRegex(SetupError, key):
                    merge_hooks(raw)

    def test_doctor_says_when_codex_hooks_are_off_and_mentions_trust(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _init_policy(root)
            project = Project(root, user_data={})
            self.assertTrue(project.connection.register(build_codex_extension()))
            project.setup.apply_setup(project.setup.plan_setup(mode="project"), confirmed=True)
            _git(root, "add", "sk8r.toml")
            _git(root, "commit", "--no-gpg-sign", "--allow-empty", "-m", "Confirm setup policy")
            cases = (
                ("[features]\nhooks = false\n", "broken"),
                ("features.codex_hooks = false\n", "broken"),
                ("[features]\nhooks = true\ncodex_hooks = false\n", "ok"),
                ('[features]\nhooks = "true"\n', "broken"),
                ("features = 1\n", "broken"),
                ("[features]\nhooks = true\ncodex_hooks = 0\n", "broken"),
                ('model = "gpt"\n', "ok"),
                ("[features\n", "broken"),
            )
            with mock.patch.object(CodexTruck, "_check_program", return_value=None):
                for text, status in cases:
                    (root / CONFIG_PATH).write_text(text, encoding="utf-8")
                    finding = _doctor(root)
                    with self.subTest(text=text):
                        self.assertEqual(finding["status"], status)
                        self.assertIn("trust", " ".join(finding["notes"]))
            (root / CONFIG_PATH).unlink()
            with mock.patch("sk8r.trucks.shared.project_files.find_program", return_value="git"):
                self.assertIn("--check` failed", _doctor(root)["summary"])

    def test_setup_rejects_a_merge_that_exceeds_its_read_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = Project(root, user_data={})
            self.assertTrue(project.connection.register(build_codex_extension()))
            hooks_path = root / HOOKS_PATH
            hooks_path.parent.mkdir()
            hooks_path.write_text(
                json.dumps({"description": "\u00e9" * 524_200}, ensure_ascii=False), encoding="utf-8"
            )
            plan = project.setup.plan_setup(mode="project")
            self.assertEqual([failure.owner for failure in plan.failures], ["codex"])
            self.assertIn("setup size limit", plan.failures[0].reason)
            finding = _doctor(root)
            self.assertEqual(finding["status"], "broken")
            self.assertIn("setup size limit", finding["summary"])
            self.assertFalse([action for action in plan.actions if action.owner == "codex"])


if __name__ == "__main__":
    unittest.main()
