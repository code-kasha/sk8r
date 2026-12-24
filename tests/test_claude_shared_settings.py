"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High)
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/claude.md
"""

from __future__ import annotations

import json
import unittest
from typing import Any

from sk8r.trucks.claude.config import HOOK_COMMAND, expected_groups, guard_state, merge_settings


def _settings(hooks: dict[str, Any]) -> bytes:
    return json.dumps({"hooks": hooks}).encode()


class ClaudeSharedSettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        expected = expected_groups()
        handler = {"type": "command", "command": HOOK_COMMAND, "args": [], "timeout": 15}
        self.write_group = expected["PreToolUse"]
        self.shell_groups = [
            {"matcher": tool, "hooks": [{**handler, "if": f"{tool}(rm *)", "onFailure": "block"}]}
            for tool in ("Bash", "PowerShell")
        ]
        self.after = [{"matcher": "Bash|PowerShell", "hooks": [{**handler, "asyncRewake": True}]}]
        self.newer = {
            "PreToolUse": [self.write_group, *self.shell_groups],
            "PostToolUse": self.after,
            "PostToolUseFailure": self.after,
            "SessionStart": [expected["SessionStart"]],
        }

    def test_claude_setup_keeps_hooks_from_a_newer_sk8r(self) -> None:
        settings = _settings(self.newer)
        self.assertEqual(guard_state(settings), "ready")
        self.assertEqual(merge_settings(settings), settings)

        user_group = {"matcher": "Bash", "hooks": [{"type": "command", "command": "lint"}]}
        weak_write = {**self.write_group, "matcher": "Write"}
        for name, write_groups in (("changed", [weak_write]), ("removed", [])):
            with self.subTest(write_guard=name):
                broken = _settings({**self.newer, "PreToolUse": [user_group, *write_groups, *self.shell_groups]})
                self.assertEqual(guard_state(broken), "weakened")
                repaired = merge_settings(broken)
                self.assertEqual(guard_state(repaired), "ready")
                expected = {**self.newer, "PreToolUse": [user_group, *self.newer["PreToolUse"]]}
                self.assertEqual(json.loads(repaired)["hooks"], expected)

    def test_claude_setup_still_replaces_hooks_that_would_fail(self) -> None:
        handler = self.shell_groups[0]["hooks"][0]
        cases = (
            ("PreToolUse", {"matcher": "Bash|Write", "hooks": [handler]}),
            ("PreToolUse", {"matcher": "", "hooks": [handler]}),
            ("PreToolUse", {"hooks": [handler]}),
            ("Stop", {"hooks": [handler]}),
        )
        for event, extra in cases:
            with self.subTest(event=event, matcher=extra.get("matcher")):
                hooks = {**self.newer, event: [*self.newer.get(event, []), extra]}
                self.assertEqual(json.loads(merge_settings(_settings(hooks)))["hooks"], self.newer)


if __name__ == "__main__":
    unittest.main()
