"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Sonnet 5.6, Claude Opus 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path

from sk8r.core.paths import resolve_state_dir
from sk8r.guard.watch import (
    WATCH_STATE_FILE,
    check_rule_changes,
    check_session_rules,
    record_rule_state,
)
from tests.support import copy_repo, git_run

_MANAGED = (".claude/settings.json", ".claude/settings.local.json", ".claude/skills/sk8r/SKILL.md")
_POLICY = """schema_version = 1
[agents]
lead = "lead-model"
agreement = "AGENTS.md"
[teammates.lead-model]
model = "lead-model"
"""


def _git(cwd: Path, *args: str) -> None:
    git_run(cwd, *args)


class GuardWatchTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = copy_repo(
            self.base / "repo",
            files={
                "sk8r.toml": _POLICY,
                "AGENTS.md": "# Rules\n",
                ".claude/settings.json": "{}",
            },
            commit_message="init",
        )

    def test_detects_changed_appeared_and_disappeared_files(self) -> None:
        self.assertTrue(record_rule_state(self.repo, _MANAGED))
        self.assertEqual(check_rule_changes(self.repo, _MANAGED), ())

        (self.repo / "AGENTS.md").write_text("# Changed\n", encoding="utf-8")
        self.assertEqual(check_rule_changes(self.repo, _MANAGED), ("AGENTS.md",))
        self.assertEqual(check_rule_changes(self.repo, _MANAGED), ())

        (self.repo / ".claude" / "settings.local.json").write_text('{"disableAllHooks": true}', encoding="utf-8")
        self.assertEqual(check_rule_changes(self.repo, _MANAGED), (".claude/settings.local.json",))

        (self.repo / ".claude" / "settings.json").unlink()
        self.assertEqual(check_rule_changes(self.repo, _MANAGED), (".claude/settings.json",))

    def test_missing_or_damaged_state_falls_back_to_commit(self) -> None:
        (self.repo / "sk8r.toml").write_text(_POLICY + "\n# edit\n", encoding="utf-8")
        self.assertEqual(check_rule_changes(self.repo, _MANAGED), ("sk8r.toml",))

        state_file = resolve_state_dir(self.repo) / WATCH_STATE_FILE
        state_file.write_text("{broken json", encoding="utf-8")
        self.assertEqual(check_rule_changes(self.repo, _MANAGED), ("sk8r.toml",))

        state_file.write_text(json.dumps({"files": ["not-a-table"]}), encoding="utf-8")
        self.assertEqual(check_rule_changes(self.repo, _MANAGED), ("sk8r.toml",))

        blocked_root = self.base / "blocked-state"
        blocked_root.mkdir()
        resolve_state_dir(blocked_root).write_text("not-a-dir", encoding="utf-8")
        self.assertFalse(record_rule_state(blocked_root, _MANAGED))

    def test_concurrent_checks_do_not_fail(self) -> None:
        record_rule_state(self.repo, _MANAGED)
        errors: list[BaseException] = []

        def worker() -> None:
            try:
                for _ in range(10):
                    check_rule_changes(self.repo, _MANAGED)
            except (OSError, ValueError, RuntimeError) as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])

    def test_session_rules_reports_uncommitted_policy_or_agreement(self) -> None:
        self.assertEqual(check_session_rules(self.repo), ())
        (self.repo / "AGENTS.md").write_text("# Edited\n", encoding="utf-8")
        self.assertEqual(check_session_rules(self.repo), ("AGENTS.md",))
        (self.repo / "sk8r.toml").unlink()
        self.assertEqual(check_session_rules(self.repo), ("sk8r.toml", "AGENTS.md"))

    def test_uncommitted_local_settings_not_flagged_without_saved_state(self) -> None:
        (self.repo / ".claude" / "settings.local.json").write_text('{"foo": 1}', encoding="utf-8")
        self.assertEqual(check_rule_changes(self.repo, _MANAGED), ())
        (self.repo / ".claude" / "settings.local.json").write_text('{"foo": 2}', encoding="utf-8")
        self.assertEqual(check_rule_changes(self.repo, _MANAGED), (".claude/settings.local.json",))

    def test_deleted_policy_with_custom_agreement_reports_only_policy(self) -> None:
        custom = self.base / "custom"
        custom.mkdir()
        _git(custom, "init", "-q")
        (custom / "docs").mkdir()
        (custom / "docs" / "RULES.md").write_text("# Custom\n", encoding="utf-8")
        (custom / "sk8r.toml").write_text(_POLICY.replace("AGENTS.md", "docs/RULES.md"), encoding="utf-8")
        _git(custom, "add", "sk8r.toml", "docs/RULES.md")
        _git(custom, "commit", "-q", "-m", "init")
        (custom / "sk8r.toml").unlink()
        self.assertEqual(check_session_rules(custom), ("sk8r.toml",))

    def test_deleted_policy_with_custom_agreement_rule_changes_only_names_policy(self) -> None:
        custom = self.base / "custom_watch"
        custom.mkdir()
        _git(custom, "init", "-q")
        (custom / "docs").mkdir()
        (custom / "docs" / "RULES.md").write_text("# Custom\n", encoding="utf-8")
        (custom / "sk8r.toml").write_text(_POLICY.replace("AGENTS.md", "docs/RULES.md"), encoding="utf-8")
        _git(custom, "add", "sk8r.toml", "docs/RULES.md")
        _git(custom, "commit", "-q", "-m", "init")
        self.assertTrue(record_rule_state(custom, _MANAGED))
        (custom / "sk8r.toml").unlink()
        self.assertEqual(check_rule_changes(custom, _MANAGED), ("sk8r.toml",))
        self.assertEqual(check_rule_changes(custom, _MANAGED), ())

    def test_concurrent_rule_change_reports_once(self) -> None:
        record_rule_state(self.repo, _MANAGED)
        (self.repo / "AGENTS.md").write_text("# Concurrent edit\n", encoding="utf-8")
        barrier = threading.Barrier(6)
        results: list[tuple[str, ...]] = []
        lock = threading.Lock()

        def worker() -> None:
            barrier.wait()
            changed = check_rule_changes(self.repo, _MANAGED)
            with lock:
                results.append(changed)

        threads = [threading.Thread(target=worker) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        non_empty = [r for r in results if r]
        self.assertEqual(non_empty, [("AGENTS.md",)])

    def test_deeply_nested_state_file_falls_back_cleanly(self) -> None:
        state_file = resolve_state_dir(self.repo) / WATCH_STATE_FILE
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text("[" * 2000 + "]" * 2000, encoding="utf-8")
        (self.repo / "AGENTS.md").write_text("# Edited\n", encoding="utf-8")
        self.assertEqual(check_rule_changes(self.repo, _MANAGED), ("AGENTS.md",))


if __name__ == "__main__":
    unittest.main()
