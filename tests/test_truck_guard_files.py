"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-25
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.trucks.antigravity import config as antigravity
from sk8r.trucks.antigravity.hook import handle_pre_tool_use as antigravity_check
from sk8r.trucks.claude import config as claude
from sk8r.trucks.claude.hook import handle_pre_tool_use as claude_check
from sk8r.trucks.codex import config as codex
from sk8r.trucks.codex.hook import dispatch_hook_payload as codex_check
from sk8r.trucks.opencode import config as opencode
from sk8r.trucks.opencode.hook import handle_tool_execute_before as opencode_check
from sk8r.trucks.shared.protected_files import GUARD_FILES

_MODEL = "test-model"
_POLICY = f"""schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
lead = "lead"
agreement = "AGENTS.md"

[teammates.lead]
display_name = "Lead"
model = "{_MODEL}"
role = "Lead"
"""


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


class TruckGuardFileTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "proj"
        self.root.mkdir()
        _git(self.root, "init")
        (self.root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
        (self.root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-m", "init")
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("CLAUDE_PROJECT_DIR", None)

    def _antigravity(self, relative: str, model: str = _MODEL) -> str:
        call = {"name": "write_to_file", "args": {"TargetFile": str(self.root / relative)}}
        root = str(self.root)
        return antigravity_check({"workspacePaths": [root], "cwd": root, "modelName": model, "toolCall": call})["decision"]

    def _decisions(self, relative: str) -> dict[str, str]:
        root, path = str(self.root), str(self.root / relative)
        patch = f"*** Begin Patch\n*** Update File: {relative}\n@@\n-a\n+b\n*** End Patch"
        hooks: dict[str, dict[str, Any]] = {
            "claude": claude_check(
                {"tool_name": "Write", "tool_input": {"file_path": path}, "cwd": root, "model": _MODEL}
            ),
            "codex": codex_check(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "apply_patch",
                    "tool_input": {"command": patch},
                    "cwd": root,
                    "model": _MODEL,
                }
            ),
            "opencode": opencode_check(
                {"tool": "write", "input": {"filePath": path}, "cwd": root, "worktree": root, "model": _MODEL}
            ),
        }
        found = {"antigravity": self._antigravity(relative)}
        for name, answer in hooks.items():
            details = answer.get("hookSpecificOutput", answer)
            found[name] = details.get("permissionDecision") or details.get("decision") or "allow"
        return found

    def test_antigravity_denies_hard_links_to_protected_files(self) -> None:
        plugin = self.root / antigravity.PLUGIN_HOOKS_REL
        plugin.parent.mkdir(parents=True)
        plugin.write_text("{}\n", encoding="utf-8")
        (self.root / "plain.txt").write_text("x\n", encoding="utf-8")
        for number, name in enumerate(("sk8r.toml", "AGENTS.md", antigravity.PLUGIN_HOOKS_REL)):
            link = f"link-{number}.txt"
            os.link(self.root / name, self.root / link)
            for model in (_MODEL, "auto"):
                with self.subTest(name=name, model=model):
                    self.assertEqual(self._antigravity(link, model), "deny")
        os.link(self.root / "plain.txt", self.root / "plain-link.txt")
        for model in (_MODEL, "auto"):
            self.assertEqual(self._antigravity("plain-link.txt", model), "deny")
        self.assertEqual(self._antigravity("other.txt", "auto"), "ask")

    def test_every_tool_protects_the_guard_files_of_all_tools(self) -> None:
        extra = (
            ".codex/config.toml",
            ".CLAUDE/Settings.json",
            f"{claude.SKILL_DIR}/extra.md",
            f"{antigravity.PLUGIN_REL_DIR}/extra.json",
            f"{opencode.ALT_PLUGIN_DIR}/other.js",
            "packages/app/opencode.json",
        )
        for relative in (*GUARD_FILES, *extra):
            with self.subTest(relative=relative):
                self.assertEqual(set(self._decisions(relative).values()), {"deny"}, self._decisions(relative))

    def test_every_tool_denies_hard_links_to_another_tools_guard_file(self) -> None:
        for number, name in enumerate((claude.SETTINGS_PATH, codex.HOOKS_PATH, opencode.PLUGIN_PATH)):
            target = self.root / name
            target.parent.mkdir(parents=True)
            target.write_text("a\n", encoding="utf-8")
            os.link(target, self.root / f"link-{number}.txt")
            with self.subTest(name=name):
                self.assertEqual(set(self._decisions(f"link-{number}.txt").values()), {"deny"})

    def test_other_files_beside_the_guard_files_stay_writable(self) -> None:
        for relative in (
            "src/app.py",
            ".claude/commands/build.md",
            ".claude/skills/mine/SKILL.md",
            ".agents/skills/mine/SKILL.md",
            ".agents/plugins/mine/plugin.json",
            ".opencode/skills/mine/SKILL.md",
            ".codexrc",
        ):
            with self.subTest(relative=relative):
                self.assertEqual(set(self._decisions(relative).values()), {"allow"}, self._decisions(relative))

    def test_a_plain_file_named_like_a_tool_folder_blocks_nothing(self) -> None:
        for name in (".claude", ".agents", ".opencode"):
            (self.root / name).write_text("x\n", encoding="utf-8")
        self.assertEqual(set(self._decisions("src/app.py").values()), {"allow"})

    def test_shared_list_covers_every_file_the_tools_manage(self) -> None:
        managed = {
            *claude.MANAGED_FILES,
            antigravity.PLUGIN_MANIFEST_REL,
            antigravity.PLUGIN_HOOKS_REL,
            antigravity.PLUGIN_SKILL_REL,
            codex.HOOKS_PATH,
            codex.SKILL_PATH,
            *opencode.PROTECTED_FILES,
        }
        self.assertLessEqual(managed, set(GUARD_FILES))


if __name__ == "__main__":
    unittest.main()
