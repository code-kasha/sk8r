"""Usage hooks and cost reports use only local metadata."""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from time import monotonic
from unittest import mock

from support import TempDirTestCase, init_repo, run_cli, source_env

from sk8r import budget, budget_hook, context_hook
from sk8r.config import ConfigError, load_config

_CONFIG = 'schema_version = 1\n[project]\nname = "example"\n'


class BudgetTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = self.tmp / "project"
        self.root.mkdir()
        self.config = self.root / "sk8r.toml"
        self.config.write_text(_CONFIG, encoding="utf-8")
        self.record = self.root / "log.md"
        self.record.write_bytes(b"first\r\ns\xc3\xa9cret\r\nthird\r\n")

    def event(self, name="Read", *, chat="chat-one", **fields):
        return {
            "hook_event_name": "PostToolUse",
            "tool_name": name,
            "session_id": chat,
            "cwd": str(self.root),
            **fields,
        }

    def observe(self, event, tool="claude", **kwargs):
        budget_hook.observe(tool, event, monotonic() + 2, **kwargs)

    def rows(self):
        return [
            json.loads(line)
            for file in sorted((self.root / ".sk8r/usage").glob("*.jsonl"))
            for line in file.read_text(encoding="utf-8").splitlines()
        ]

    def cli(self, *args):
        with mock.patch("pathlib.Path.cwd", return_value=self.root):
            return run_cli("cost", *args)

    def test_hook_executable_is_silent_and_records_only_disk_metadata(self):
        init_repo(self.root)
        result = subprocess.run(
            [sys.executable, "-m", "sk8r", "cost", "hook", "claude"],
            input=json.dumps(
                self.event(
                    tool_input={"file_path": str(self.record), "offset": 2, "limit": 1},
                    tool_response={"file": {"content": "secret response"}},
                )
            ),
            cwd=self.tmp,
            env=source_env(),
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual((result.stdout, result.stderr), ("", ""))
        [row] = self.rows()
        self.assertEqual(
            {key: value for key, value in row.items() if key != "time"},
            {
                "chat": "chat-one",
                "tool": "claude",
                "kind": "read",
                "path": "log.md",
                "scope": "lines 2-2",
                "bytes": 9,
                "estimated": False,
            },
        )
        ignored = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=all"],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertNotIn(".sk8r/usage", ignored.stdout)

    def test_codex_shell_estimates_and_commands_omit_arguments_and_output(self):
        for command, response in (
            ("cat log.md", "first"),
            (["bash", "-lc", "sed -n '2,3p' log.md"], "ignored"),
            ("head -n 1 log.md", "first"),
            ("rg -n 'secret search term' log.md", "2:sécret\n"),
            ("uv run sk8r pulse show", "secret output"),
            ("cat log.md | head", "unsafe to infer"),
        ):
            self.observe(self.event("Bash", tool_input={"command": command}, tool_response=response), "codex")
        rows = self.rows()
        self.assertEqual([row["scope"] for row in rows], ["whole", "lines 2-3", "lines 1-1", "lines 2", "output"])
        self.assertTrue(all(row["estimated"] for row in rows))
        self.assertEqual(rows[-1]["path"], "sk8r pulse")
        self.assertEqual(rows[-1]["bytes"], len("secret output"))
        self.assertNotIn("secret", json.dumps(rows))

    def test_claude_startup_captures_parent_rules_imports_and_output(self):
        init_repo(self.root)
        (self.tmp / "CLAUDE.md").write_bytes(b"parent")
        (self.tmp / "AGENTS.md").write_bytes(b"not loaded")
        (self.root / "CLAUDE.md").write_bytes(b"@AGENTS.md\n")
        (self.root / "AGENTS.md").write_bytes(b"@CLAUDE.md\n")
        env_file = self.tmp / "claude.env"
        start = self.event(hook_event_name="SessionStart", source="startup")
        with mock.patch.dict(os.environ, {"CLAUDE_ENV_FILE": str(env_file)}):
            self.observe(start)
        with (
            mock.patch.object(context_hook, "_pulse_line", return_value=("Pulsé", False)),
            mock.patch.object(context_hook, "_emit") as emit,
        ):
            context_hook._startup(start, monotonic() + 2, tool="claude")
        emit.assert_called_once()
        rows = self.rows()
        self.assertEqual({row["kind"] for row in rows}, {"start"})
        self.assertEqual(
            {row["path"]: row["bytes"] for row in rows},
            {"../CLAUDE.md": 6, "CLAUDE.md": 11, "AGENTS.md": 11, "sk8r startup hook": 6},
        )
        self.assertIn("export SK8R_COST_CHAT='chat-one'", env_file.read_text(encoding="utf-8"))

    def test_claude_startup_uses_agents_in_ancestors_without_claude_files(self):
        init_repo(self.root)
        (self.tmp / "AGENTS.md").write_bytes(b"workspace rules")
        (self.root / "AGENTS.md").write_bytes(b"project rules")
        self.observe(self.event(hook_event_name="SessionStart", source="startup"))
        self.assertEqual(
            {row["path"]: row["bytes"] for row in self.rows()},
            {"../AGENTS.md": 15, "AGENTS.md": 13},
        )

    def test_codex_startup_uses_agents_files_between_git_root_and_cwd(self):
        init_repo(self.root)
        subdir = self.root / "subdir"
        subdir.mkdir()
        (self.tmp / "AGENTS.md").write_bytes(b"outside git root")
        (self.root / "AGENTS.md").write_bytes(b"@imported.md\n")
        (self.root / "imported.md").write_bytes(b"ignored import")
        (subdir / "CLAUDE.md").write_bytes(b"ignored Claude instructions")
        (subdir / "AGENTS.md").write_bytes(b"subdir rules")
        self.observe(self.event(cwd=str(subdir), hook_event_name="SessionStart", source="startup"), "codex")
        self.assertEqual([row["path"] for row in self.rows()], ["AGENTS.md", "subdir/AGENTS.md"])

    def test_plain_git_repo_is_unmeasured_until_it_has_a_workspace_map(self):
        self.config.unlink()
        init_repo(self.root)
        event = self.event(tool_input={"file_path": str(self.record)})
        self.observe(event)
        self.assertFalse((self.root / ".sk8r").exists())
        workspace = self.root / ".workspace"
        workspace.mkdir()
        (workspace / "workspace.toml").write_text("[projects]\n", encoding="utf-8")
        self.observe(event)
        self.assertEqual([row["path"] for row in self.rows()], ["log.md"])

    def test_partial_reads_stream_large_files(self):
        first = b"x" * (300 * 1024) + b"\r\n"
        self.record.write_bytes(first + b"second\r\nlast")
        for start, count in ((1, 1), (2, 2), (4, 1)):
            self.observe(
                self.event(
                    tool_input={"file_path": str(self.record)},
                    tool_response={"file": {"startLine": start, "numLines": count}},
                )
            )
        self.assertEqual(
            [(row["scope"], row["bytes"]) for row in self.rows()],
            [("lines 1-1", len(first)), ("lines 2-3", len(b"second\r\nlast"))],
        )

    def test_disabled_and_private_projects_do_not_create_usage(self):
        self.config.write_text(_CONFIG + '[budget]\nmeasure = "off"\n', encoding="utf-8")
        self.assertFalse(load_config(self.root).measure_budget)
        self.observe(self.event(tool_input={"file_path": str(self.record)}))
        self.assertFalse((self.root / ".sk8r").exists())
        self.config.write_text(_CONFIG + '[budget]\nmeasure = "invalid"\n', encoding="utf-8")
        with self.assertRaisesRegex(ConfigError, "budget.measure"):
            load_config(self.root)
        self.config.write_text(_CONFIG, encoding="utf-8")
        workspace = self.tmp / ".workspace"
        workspace.mkdir()
        (workspace / "workspace.toml").write_text(
            '[projects.example]\npath = "project"\nname = "Displayed"\nnote = "private: secret"\n',
            encoding="utf-8",
        )
        self.observe(self.event(tool_input={"file_path": str(self.record)}))
        self.assertFalse((self.root / ".sk8r").exists())
        self.assertEqual(self.cli(), (0, "Displayed\n", ""))
        self.assertEqual(budget.root_for(self.tmp), self.tmp)
        self.observe(self.event(cwd=str(self.tmp), tool_input={"file_path": str(self.record)}))
        self.assertFalse((self.tmp / ".sk8r").exists())

    def test_reports_and_clear_prune_only_usage_buckets(self):
        for chat in ("chat-one", "chat-two"):
            self.observe(self.event(chat=chat, tool_input={"file_path": str(self.record)}))
        folder = budget.directory(self.root)
        expired = folder / ((datetime.now(UTC).date() - timedelta(days=31)).isoformat() + ".jsonl")
        expired.write_bytes(b"expired")
        unrelated = folder / "keep.txt"
        unrelated.write_bytes(b"keep")
        code, report, err = self.cli("--chat", "chat-one")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Chat chat-one", report)
        self.assertIn("Start cost estimate", report)
        self.assertIn("log.md  1", report)
        self.assertIn("Check /context", report)
        self.assertFalse(expired.exists())
        code, report, err = self.cli("--since", "7d")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("2 chats. Average start cost", report)
        self.assertIn("Average start cost: no starts recorded", report)
        self.assertIn("Repeated reads\n  log.md  2", report)
        self.assertEqual(self.cli("clear")[0], 0)
        self.assertEqual(self.rows(), [])
        self.assertTrue(unrelated.exists())

    def test_since_averages_startup_only_over_chats_with_a_recorded_start(self):
        self.observe(self.event(chat="started"), startup_bytes=400)
        self.observe(self.event(chat="read-only", tool_input={"file_path": str(self.record)}))
        code, report, err = self.cli("--since", "7d")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("2 chats. Average start cost: ~100 tokens", report)

    def test_claude_report_ignores_inherited_codex_chat_id(self):
        self.observe(self.event(chat="codex-chat"), "codex", startup_bytes=400)
        self.observe(self.event(chat="claude-chat"), startup_bytes=800)
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1", "CODEX_THREAD_ID": "codex-chat"}):
            os.environ.pop("SK8R_COST_CHAT", None)
            os.environ.pop("CLAUDE_SESSION_ID", None)
            code, report, err = self.cli()
            self.assertEqual((code, err), (0, ""))
            self.assertIn("Chat ID unavailable. Showing the most recently recorded chat.", report)
            self.assertIn("Chat claude-chat", report)
            with mock.patch.dict(os.environ, {"SK8R_COST_CHAT": "claude-chat"}):
                report = self.cli()[1]
                self.assertIn("Chat claude-chat", report)
                self.assertNotIn("Chat ID unavailable", report)
                self.assertIn("Chat codex-chat", self.cli("--chat", "codex-chat")[1])
            del os.environ["CLAUDECODE"]
            self.assertIn("Chat codex-chat", self.cli()[1])

    def test_agy_records_startup_read_file_and_run_command(self):
        (self.root / "AGENTS.md").write_text("Agent rules\n", encoding="utf-8")
        (self.root / "GEMINI.md").write_text("Gemini rules\n", encoding="utf-8")
        self.observe(
            {
                "conversationId": "agy-chat",
                "rootConversationId": "agy-chat",
                "cwd": str(self.root),
                "hookEventName": "SessionStart",
            },
            "agy",
        )
        self.observe(
            {
                "conversationId": "agy-chat",
                "rootConversationId": "agy-chat",
                "cwd": str(self.root),
                "hookEventName": "PostToolUse",
                "toolCall": {
                    "id": "c1",
                    "name": "read_file",
                    "args": {"Path": str(self.record), "StartLine": 1, "EndLine": 2},
                },
            },
            "agy",
        )
        self.observe(
            {
                "conversationId": "agy-chat",
                "rootConversationId": "agy-chat",
                "cwd": str(self.root),
                "hookEventName": "PostToolUse",
                "result": "Command exited with code 0.\n\nCommand output:\nstatus output\n",
                "toolCall": {"id": "c2", "name": "run_command", "args": {"CommandLine": "sk8r status"}},
            },
            "agy",
        )
        # Subagent events are ignored.
        self.observe(
            {
                "conversationId": "agy-sub",
                "rootConversationId": "agy-chat",
                "cwd": str(self.root),
                "hookEventName": "PostToolUse",
                "toolCall": {"id": "c3", "name": "read_file", "args": {"Path": str(self.record)}},
            },
            "agy",
        )
        rows = self.rows()
        self.assertEqual({row["tool"] for row in rows}, {"agy"})
        self.assertEqual({row["chat"] for row in rows}, {"agy-chat"})
        paths = [row["path"] for row in rows]
        self.assertIn("AGENTS.md", paths)
        self.assertIn("GEMINI.md", paths)
        self.assertIn("log.md", paths)
        self.assertIn("sk8r status", paths)
