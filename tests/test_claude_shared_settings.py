"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/claude.md
"""

from __future__ import annotations

import json
import unittest
from typing import Any

from sk8r.trucks.claude.config import expected_groups, guard_state, merge_settings


def _settings(hooks: dict[str, Any]) -> bytes:
    return json.dumps({"hooks": hooks}).encode()


class ClaudeSharedSettingsTests(unittest.TestCase):
    def test_claude_setup_repairs_the_write_guard_and_keeps_the_rest(self) -> None:
        expected = expected_groups()
        write_group, *shell_groups = expected["PreToolUse"]
        user_group = {"matcher": "Bash", "hooks": [{"type": "command", "command": "lint"}]}
        weak_write = {**write_group, "matcher": "Write"}
        for name, write_groups in (("changed", [weak_write]), ("removed", [])):
            with self.subTest(write_guard=name):
                broken = _settings({**expected, "PreToolUse": [user_group, *write_groups, *shell_groups]})
                self.assertEqual(guard_state(broken), "weakened")
                repaired = merge_settings(broken)
                self.assertEqual(guard_state(repaired), "ready")
                wanted = {**expected, "PreToolUse": [user_group, *expected["PreToolUse"]]}
                self.assertEqual(json.loads(repaired)["hooks"], wanted)

    def test_claude_setup_still_replaces_hooks_that_would_fail(self) -> None:
        expected = expected_groups()
        handler = expected["PreToolUse"][0]["hooks"][0]
        cases = (
            ("PreToolUse", {"matcher": "Bash|Write", "hooks": [handler]}),
            ("PreToolUse", {"hooks": [handler]}),
            ("Stop", {"hooks": [handler]}),
        )
        for event, extra in cases:
            with self.subTest(event=event, matcher=extra.get("matcher")):
                hooks = {**expected, event: [*expected.get(event, []), extra]}
                self.assertEqual(json.loads(merge_settings(_settings(hooks)))["hooks"], expected)


if __name__ == "__main__":
    unittest.main()
