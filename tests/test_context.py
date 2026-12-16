import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path
from threading import Event
from time import monotonic
from typing import Any
from unittest.mock import ANY, patch

from support import run_cli, source_env

from sk8r import context, context_cache, context_history, context_hook
from sk8r.config import ConfigError, load_config

OPUS = "claude-opus-5-5"
SOL = "gpt-6.2-sol"
ASTRA = "gpt-6.2-astra"
NOTICE = {
    "systemMessage": 'This chat is getting long. Say "wrap up", then start a new chat.',
    "hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": (
            "Follow the project's wrap-up rules. If none exist, save the state, decisions and next step in the plan and log. "
            "Give the user the next chat's first message."
        ),
    },
}
PRIVATE = "private prompt/session é 41902"


def assistant(tokens: int, model: str = OPUS, **extra: Any) -> context.Record:
    return {
        "type": "assistant",
        "version": "2.1.339",
        "entrypoint": "t3-code",
        "message": {"model": model, "usage": {"input_tokens": tokens}, "content": PRIVATE},
        **extra,
    }


def boundary(tokens: int, timestamp: datetime, trigger: str = "auto") -> context.Record:
    return {
        "type": "system",
        "subtype": "compact_boundary",
        "timestamp": timestamp.isoformat(),
        "compactMetadata": {"trigger": trigger, "preTokens": tokens},
    }


def codex_event(event: str, **payload: Any) -> context.Record:
    return {"type": "event_msg", "payload": {"type": event, **payload}}


def codex_count(tokens: int, window: int | None = 475000) -> context.Record:
    return codex_event(
        "token_count",
        info={
            "last_token_usage": {"total_tokens": tokens},
            "total_token_usage": {"total_tokens": 9999999},
            "model_context_window": window,
        },
    )


def codex_model(model: str) -> context.Record:
    return {"type": "turn_context", "payload": {"model": model}}


class ContextTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="sk8r context ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root / "é project"
        self.project.mkdir()
        (self.project / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        self.cwd = self.project / "nested folder"
        self.cwd.mkdir()
        self.logs = self.root / "chat logs"
        self.logs.mkdir()
        self.claude = self.logs / "claude session.jsonl"
        self.codex = self.logs / "rollout-2026-12-08-session.jsonl"
        self.state = self.root / "private state"
        self.claude_home = self.root / "Claude settings"
        self.codex_home = self.root / "Codex settings"
        patcher = patch.dict(
            os.environ,
            {
                "CLAUDE_CONFIG_DIR": str(self.claude_home),
                "CODEX_HOME": str(self.codex_home),
                "LOCALAPPDATA": str(self.state),
                "XDG_STATE_HOME": str(self.state),
                "SK8R_DEFAULTS": str(self.root / "defaults.toml"),
                "CLAUDE_CODE_AUTO_COMPACT_WINDOW": "",
                "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "",
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, path: Path, *lines: context.Record | bytes) -> None:
        if path.name.startswith("rollout-"):
            lines = (
                {
                    "type": "session_meta",
                    "payload": {
                        "cli_version": "0.174.0",
                        "originator": "t3-code",
                        "model_provider": "openai",
                        "cwd": str(self.cwd),
                    },
                },
                *lines,
            )
        path.write_bytes(
            b"".join(line if isinstance(line, bytes) else json.dumps(line).encode() + b"\n" for line in lines)
        )

    def read(self, tool: str, path: Path, *, limit: int = context.CURRENT_BYTES) -> context.Transcript:
        return context.read_transcript(tool, path, monotonic() + 5, limit=limit)

    def config(self, body: str) -> None:
        (self.project / "sk8r.toml").write_text(
            f'schema_version = 1\n[project]\nname = "example"\n{body}', encoding="utf-8"
        )

    def payload(self, path: Path, **extra: Any) -> bytes:
        event = {
            "hook_event_name": "UserPromptSubmit",
            "transcript_path": str(path),
            "cwd": str(self.cwd),
            "session_id": f"../../{PRIVATE}",
            "prompt": PRIVATE,
            **extra,
        }
        return json.dumps(event, ensure_ascii=False).encode()

    def run_hook(self, tool: str, payload: bytes) -> bytes:
        result = subprocess.run(
            [sys.executable, "-m", "sk8r.context_hook", tool],
            input=payload,
            capture_output=True,
            check=False,
            cwd=self.cwd,
            env=source_env(),
            timeout=8,
        )
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        return result.stdout

    def test_threshold_precedence_and_bundled_models(self) -> None:
        self.assertEqual(context.resolve_point("claude", OPUS, 300000, 400000, 350000), 300000)
        self.assertEqual(context.resolve_point("claude", OPUS, None, 400000, 350000), 400000)
        self.assertEqual(context.resolve_point("claude", OPUS, None, None, 350000), 350000)
        self.assertEqual(context.resolve_point("claude", OPUS, None, None, None), 364966)
        self.assertEqual(context.resolve_point("codex", SOL, None, None, None), 450000)
        self.assertEqual(context.resolve_point("codex", ASTRA, None, None, None), 244800)
        self.assertEqual(context.resolve_point("codex", "gpt-6.1-terra", None, None, None), 450000)
        self.assertEqual(context.resolve_point("codex", "unknown", None, None, None), 100000)
        self.assertIsNone(context.resolve_point("other", "unknown", None, None, None))

    def test_project_setting_validation(self) -> None:
        self.config('[context]\nwarn_at_tokens = 200000\n[context.compaction_tokens.codex]\n"gpt-6.2-sol" = 321000\n')
        self.assertEqual(load_config(self.project).warn_at_tokens, 200000)
        self.assertEqual(load_config(self.project).compaction_tokens, {"codex": {SOL: 321000}})
        for invalid, location in (
            ("[contex]\n", "contex"),
            ("[context.compaction_token]\n", "context.compaction_token"),
            ("[context.compaction_tokens.claue]\n", "context.compaction_tokens.claue"),
            ('[context.compaction_tokens.codex]\n"bad model" = 4\n', "context.compaction_tokens.codex.bad model"),
            ("[context.compaction_tokens]\ncodex = 4\n", "context.compaction_tokens.codex"),
            *[
                (f"[context.compaction_tokens.claude]\nmodel = {value}\n", "context.compaction_tokens.claude.model")
                for value in ("true", "0", "-1", "1.0", '"4"')
            ],
            *[
                (f"[context]\nwarn_at_tokens = {value}\n", "context.warn_at_tokens")
                for value in ("true", "0", "-1", "1.0", '"4"')
            ],
        ):
            with self.subTest(invalid=invalid):
                self.config(invalid)
                with self.assertRaisesRegex(ConfigError, re.escape(location)):
                    load_config(self.project)

    def test_claude_cache_and_main_chat_model(self) -> None:
        record = assistant(9)
        record["message"]["usage"].update(
            cache_read_input_tokens=500, cache_creation_input_tokens=300, output_tokens=100
        )
        self.write(
            self.claude, assistant(90000), record, assistant(20000, isSidechain=True), assistant(0, "<synthetic>")
        )
        self.assertEqual(self.read("claude", self.claude).current, context.Usage(OPUS, 809, "2.1.339", ("t3-code",)))
        switched = assistant(25, "claude-sonnet-5-5")
        self.write(self.claude, record, switched)
        self.assertEqual(
            self.read("claude", self.claude).current, context.Usage("claude-sonnet-5-5", 25, "2.1.339", ("t3-code",))
        )
        switched["message"]["usage"] = {"input_tokens": True}
        self.write(self.claude, record, switched)
        self.assertIsNone(self.read("claude", self.claude).current)

    def test_claude_cache_uses_recent_distinct_samples_across_versions(self) -> None:
        now = datetime.now(UTC)
        day = timedelta(days=1)
        logs = self.claude_home / "projects" / "project"
        logs.mkdir(parents=True)
        chat = logs / self.claude.name
        self.write(chat, assistant(197000, version="2.1.400"))
        first = logs / "older chat.jsonl"
        second = logs / "second chat.jsonl"
        fork = logs / "fork.jsonl"
        third = logs / "third chat.jsonl"
        self.write(first, assistant(1), boundary(260000, now - day))
        self.write(second, assistant(1, version="2.1.330"), boundary(280000, now - 2 * day))
        fork.write_bytes(second.read_bytes())
        self.write(
            third,
            assistant(1),
            boundary(20000, now - day, "manual"),
            assistant(1),
            boundary(21000, now - 31 * day),
            assistant(1, "other-model"),
            boundary(22000, now - day),
            assistant(1, entrypoint="cli"),
            boundary(23000, now - day),
            assistant(1, version="2.1.325"),
            boundary(270000, now - 3 * day),
        )
        self.assertEqual(self.run_hook("claude", self.payload(chat)), b"")
        context_history.refresh("claude")
        self.assertIsNone(self.read("claude", second).current)
        for path in (first, second, third, fork):
            path.unlink()
        current = self.read("claude", chat).current
        assert current is not None
        point = context_cache.learned_point("claude", current, chat, now.timestamp())
        self.assertEqual(point, 260000)
        self.assertIsNone(context_cache.learned_point("claude", current, self.claude, now.timestamp()))
        self.assertIsNone(context_cache.learned_point("claude", current, chat, (now + 31 * day).timestamp()))
        self.assertEqual(json.loads(self.run_hook("claude", self.payload(chat))), NOTICE)
        self.write(chat, assistant(197000, entrypoint="cli"))
        self.assertEqual(self.run_hook("claude", self.payload(chat, session_id="another runtime")), b"")
        self.write(chat, assistant(197000))
        self.config(f"[context.compaction_tokens.claude]\n{OPUS} = 400000\n")
        self.assertEqual(self.run_hook("claude", self.payload(chat, session_id="explicit override")), b"")

    def test_codex_cache_needs_a_matching_window_and_runtime(self) -> None:
        now = datetime.now(UTC)
        logs = self.codex_home / "sessions" / f"{now.astimezone():%Y/%m/%d}"
        logs.mkdir(parents=True)
        for index, window in enumerate((475000, 475000, 475000, 258400)):
            path = logs / f"rollout-{index}.jsonl"
            self.write(
                path,
                codex_event("task_started", turn_id="turn", turn_attribution={"turn_id": "turn"}),
                codex_model(SOL),
                codex_count(448000 + index, window),
                {
                    "type": "compacted",
                    "timestamp": (now - timedelta(minutes=index)).isoformat(),
                    "payload": {
                        "latest_token_usage_record": {
                            "turn_id": "turn",
                            "model": SOL,
                            "usage": {"total_tokens": 448000 + index},
                        }
                    },
                },
            )
        context_history.refresh("codex")
        runtime = ("t3-code", "openai", context.normalized_path(str(self.cwd)))
        for window, origin, expected in (
            (475000, runtime, 448000),
            (258400, runtime, None),
            (None, runtime, None),
            (475000, ("cli", *runtime[1:]), None),
        ):
            current = context.Usage(SOL, 390000, "different version", origin, window)
            self.assertEqual(context_cache.learned_point("codex", current, self.codex, now.timestamp()), expected)

    def test_observed_reports_only_aggregates_and_refreshes_requested_cache(self) -> None:
        from sk8r.cli import main

        now = datetime.now(UTC)
        logs = self.claude_home / "projects" / self.project.name
        logs.mkdir(parents=True)
        chat = logs / "private-file-name.jsonl"
        self.write(
            chat,
            assistant(1, version="2.1.340", sessionId=PRIVATE),
            boundary(260000, now),
            assistant(1, version="2.1.341"),
            boundary(280001, now - timedelta(minutes=1)),
            assistant(1, model=str(self.root / "hidden"), version=PRIVATE),
            boundary(120000, now - timedelta(minutes=2)),
        )
        for flags in (["--json"], []):
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(["context", "observed", "--tool", "claude", *flags]), 0)
            result = output.getvalue()
            for sensitive in (PRIVATE, str(self.root), self.project.name, chat.name, "hidden"):
                self.assertNotIn(sensitive, result)
            if flags:
                self.assertEqual(
                    json.loads(result),
                    [
                        {
                            "tool": "claude",
                            "model": OPUS,
                            "versions": ["2.1.340", "2.1.341"],
                            "automatic_events": 2,
                            "min": 260000,
                            "median": 270000.5,
                            "max": 280001,
                            "checked_date": now.date().isoformat(),
                        }
                    ],
                )
            else:
                self.assertIn("Automatic events", result)
                self.assertIn("270000.5", result)
        self.assertEqual(context_cache.cache_file("claude").read_bytes(), b"{}\n")
        self.assertFalse(context_cache.cache_file("codex").exists())

    def test_observed_scans_beyond_the_tail(self) -> None:
        logs = self.claude_home / "projects" / self.project.name
        logs.mkdir(parents=True)
        chat = logs / "large.jsonl"
        self.write(chat, assistant(1), boundary(260000, datetime.now(UTC)))
        with chat.open("ab") as stream:
            for _ in range(12):
                stream.write(b"x" * context.CURRENT_BYTES + b"\n")
        self.assertEqual(self.read("claude", chat).samples, [])
        self.assertEqual(context_history.refresh("claude")[0]["automatic_events"], 1)

    def test_observed_reports_results_when_the_shared_deadline_expires(self) -> None:
        logs = self.claude_home / "projects" / self.project.name
        logs.mkdir(parents=True)
        chat = logs / "sample.jsonl"
        now = datetime.now(UTC)
        self.write(chat, assistant(1), boundary(260000, now), assistant(1), boundary(270000, now))
        ticks = iter((0, 0, 6))
        elapsed = 0

        def reader_clock() -> int:
            nonlocal elapsed
            elapsed = next(ticks)
            return elapsed

        out, err = StringIO(), StringIO()
        with (
            redirect_stdout(out),
            redirect_stderr(err),
            patch("sk8r.context_history.monotonic", side_effect=lambda: elapsed),
            patch("sk8r.context.monotonic", side_effect=reader_clock),
            patch("sk8r.context_history._candidates", return_value=[chat, chat]) as candidates,
        ):
            context_history.print_report(("claude", "codex"), as_json=True)
        candidates.assert_called_once_with("claude", ANY, 5)
        self.assertEqual(json.loads(out.getvalue())[0]["automatic_events"], 1)
        self.assertIn("scan was partial", err.getvalue())
        self.assertFalse(context_cache.cache_file("claude").exists())

    def test_hook_startup_and_large_history_guard(self) -> None:
        logs = self.claude_home / "projects" / "project"
        logs.mkdir(parents=True)
        chat = logs / self.claude.name
        self.write(chat, b"x" * (context.CURRENT_BYTES - 2000) + b"\n", assistant(250000))
        for index in range(12):
            self.write(logs / f"sibling-{index}.jsonl", b"x" * context.CURRENT_BYTES)
        with (
            patch("sk8r.context_history._scan", side_effect=AssertionError("hook must only read its cache")),
            patch("sk8r.context.read_transcript", wraps=context.read_transcript) as reader,
        ):
            context_hook._warn("claude", json.loads(self.payload(chat)), monotonic() + 0.7)
            self.assertEqual(reader.call_count, 1)
            self.assertEqual(reader.call_args.args[:2], ("claude", chat))
        # The one-second host deadline includes cold interpreter startup.
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import sys; from sk8r.context_hook import main; "
                    "assert 'sk8r.cli' not in sys.modules and 'sk8r.context_history' not in sys.modules; "
                    "sys.exit(main())"
                ),
                "claude",
            ],
            input=self.payload(chat),
            capture_output=True,
            cwd=self.cwd,
            env=source_env(),
            check=False,
            timeout=context_hook.HOOK_TIMEOUT_SECONDS,
        )
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"", b""))

    def test_codex_uses_last_total_window_and_resets_after_switch_or_compaction(self) -> None:
        self.write(self.codex, codex_model(SOL), codex_count(200000))
        state = self.read("codex", self.codex).current
        self.assertIsNotNone(state)
        assert state is not None
        self.assertEqual((state.model, state.tokens, state.window), (SOL, 200000, 475000))
        for reset in (codex_model(ASTRA), {"type": "compacted", "payload": {}}, codex_event("thread_rolled_back")):
            self.write(self.codex, codex_model(SOL), codex_count(200000), reset)
            self.assertIsNone(self.read("codex", self.codex).current)
        self.write(self.codex, codex_model(SOL), codex_count(200000), codex_model(ASTRA), codex_count(230000, 258400))
        new = self.read("codex", self.codex).current
        assert new is not None
        self.assertEqual((new.model, new.tokens, new.window), (ASTRA, 230000, 258400))

    def test_codex_compaction_needs_regular_turn_with_matching_snapshot(self) -> None:
        now = datetime.now(UTC)
        starts = [codex_event("task_started", turn_id="turn")]
        starts.append(codex_event("task_started", turn_id="turn", turn_attribution={"turn_id": "turn"}))
        checkpoint = {
            "type": "compacted",
            "timestamp": now.isoformat(),
            "payload": {
                "latest_token_usage_record": {"turn_id": "turn", "model": SOL, "usage": {"total_tokens": 450000}}
            },
        }
        for event, expected in zip(starts, ([], [450000]), strict=True):
            self.write(self.codex, event, codex_model(SOL), codex_count(450000), checkpoint)
            self.assertEqual([s.usage.tokens for s in self.read("codex", self.codex).samples], expected)
        self.write(self.codex, starts[1], codex_model(SOL), codex_count(440000), checkpoint)
        self.assertEqual(self.read("codex", self.codex).samples, [])

    def test_tail_budget_malformed_utf8_and_concurrent_append(self) -> None:
        pending = json.dumps(assistant(1200)).encode()
        self.write(self.claude, b"x" * 5000 + b"\n", assistant(1000), b'{"type":"assistant",\xff}\n')
        self.assertIsNone(self.read("claude", self.claude, limit=26).current)
        started, finish = Event(), Event()

        def append() -> None:
            with self.claude.open("ab", buffering=0) as writer:
                writer.write(pending[:30])
                started.set()
                if not finish.wait(5):
                    raise TimeoutError("reader did not release the writer")
                writer.write(pending[30:] + b"\r\n")

        with ThreadPoolExecutor() as executor:
            writing = executor.submit(append)
            try:
                self.assertTrue(started.wait(5))
                old = self.read("claude", self.claude, limit=2048).current
                assert old is not None
                self.assertEqual(old.tokens, 1000)
            finally:
                finish.set()
            writing.result()
        new = self.read("claude", self.claude, limit=2048).current
        assert new is not None
        self.assertEqual(new.tokens, 1200)
        record = json.dumps(assistant(1300)).encode()
        self.write(self.claude, b"junk\n", record)
        self.assertIsNone(self.read("claude", self.claude).current)
        self.write(self.claude, b"junk\n", record + b"\n")
        self.assertIsNotNone(self.read("claude", self.claude, limit=len(record) + 1).current)

    def test_codex_tool_settings_and_recorded_meter_precede_project_fallback(self) -> None:
        self.config('[context.compaction_tokens.codex]\n"gpt-6.2-sol" = 80000\n')
        self.write(self.codex, codex_model(SOL), codex_count(180000))
        self.assertEqual(self.run_hook("codex", self.payload(self.codex, model=SOL)), b"")
        self.codex_home.mkdir()
        (self.codex_home / "config.toml").write_text("model_auto_compact_token_limit = 240000\n", encoding="utf-8")
        self.assertEqual(json.loads(self.run_hook("codex", self.payload(self.codex, model=SOL))), NOTICE)
        self.assertEqual(self.run_hook("codex", self.payload(self.codex, model=ASTRA, session_id="new")), b"")
        usage = context.Usage(SOL, 1, "0.174.0", (), 475000)
        (self.codex_home / "config.toml").write_text("model_auto_compact_token_limit = 550000\n", encoding="utf-8")
        self.assertEqual(context_hook._codex_point(self.project, usage), 450000)
        (self.codex_home / "config.toml").write_text("model_context_window = 272000\n", encoding="utf-8")
        self.assertEqual(context_hook._codex_point(self.project, context.Usage(ASTRA, 1, "0.174.0", ())), 244800)

    def test_wrap_up_warning_in_project_without_an_agreement(self) -> None:
        self.config("[context]\nwarn_at_tokens = 1000\n")
        self.write(self.claude, assistant(1000))
        self.assertEqual(json.loads(self.run_hook("claude", self.payload(self.claude))), NOTICE)

    def test_claude_tool_setting_and_project_threshold_at_exact_boundary(self) -> None:
        self.config(f"[context.compaction_tokens.claude]\n{OPUS} = 80000\n")
        settings = self.project / ".claude" / "settings.local.json"
        settings.parent.mkdir()
        settings.write_text(
            json.dumps({"autoCompactWindow": 200000, "modelSettings": {OPUS: {"autoCompactWindow": 120000}}}),
            encoding="utf-8",
        )
        self.write(self.claude, assistant(89999))
        self.assertEqual(self.run_hook("claude", self.payload(self.claude)), b"")
        self.write(self.claude, assistant(90000))
        self.assertEqual(json.loads(self.run_hook("claude", self.payload(self.claude))), NOTICE)
        with patch.dict(
            os.environ, {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "300k", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": "90"}
        ):
            self.assertEqual(context_hook._claude_point(self.project, OPUS), 270000)
        settings.unlink()
        self.write(self.claude, assistant(60000))
        self.assertEqual(json.loads(self.run_hook("claude", self.payload(self.claude, session_id="fallback"))), NOTICE)

    def test_concurrent_hooks_emit_one_fixed_notice_per_tool_and_session(self) -> None:
        self.write(self.claude, assistant(350000))
        self.write(self.codex, codex_model(SOL), codex_count(350000))
        payload = self.payload(self.claude)
        with ThreadPoolExecutor(max_workers=6) as executor:
            pending = [executor.submit(self.run_hook, "claude", payload) for _ in range(6)]
        output = [result.result() for result in pending]
        self.assertEqual([json.loads(value) for value in output if value], [NOTICE])
        self.assertEqual(self.run_hook("claude", payload), b"")
        self.assertEqual(json.loads(self.run_hook("codex", self.payload(self.codex, model=SOL))), NOTICE)
        markers = list((self.state / "sk8r" / "context-warnings").iterdir())
        self.assertEqual(len(markers), 2)
        for marker in markers:
            self.assertRegex(marker.name, r"^[a-f0-9]{64}$")
            self.assertEqual(marker.read_bytes(), b"")

    def test_warning_cap_and_override_for_both_tools(self) -> None:
        for tool, path, make_records in (
            ("claude", self.claude, lambda tokens: (assistant(tokens),)),
            ("codex", self.codex, lambda tokens: (codex_model(SOL), codex_count(tokens))),
        ):
            for value, threshold in (("true", 200000), ("125000", 125000), ("500000", 500000)):
                with self.subTest(tool=tool, value=value):
                    self.config(f"[context]\nwarn_at_tokens = {value}\n")
                    payload = self.payload(path, session_id=value)
                    self.write(path, *make_records(threshold - 1))
                    self.assertEqual(self.run_hook(tool, payload), b"")
                    self.write(path, *make_records(threshold))
                    self.assertEqual(json.loads(self.run_hook(tool, payload)), NOTICE)

    def test_compaction_rearms_the_warning_for_the_same_chat(self) -> None:
        self.write(self.claude, assistant(200000))
        payload = self.payload(self.claude)
        self.assertEqual(json.loads(self.run_hook("claude", payload)), NOTICE)
        self.assertEqual(self.run_hook("claude", payload), b"")
        compact = self.payload(self.claude, hook_event_name="SessionStart", source="compact")
        self.assertIn("just compacted", self.run_hook("claude", compact).decode())
        self.write(self.claude, assistant(50000))
        self.assertEqual(self.run_hook("claude", payload), b"")
        self.write(self.claude, assistant(200000))
        self.assertEqual(json.loads(self.run_hook("claude", payload)), NOTICE)

    def test_missing_and_invalid_input_and_io_failure_are_silent(self) -> None:
        self.write(
            self.codex,
            codex_model(SOL),
            codex_event("token_count", info={"total_token_usage": {"total_tokens": 900000}}),
        )
        for payload in (
            b"malformed\xff",
            b"[]",
            b" " * (context_hook._INPUT_BYTES + 2),
            self.payload(self.codex),
            self.payload(self.logs / "missing.jsonl"),
            self.payload(self.logs),
            self.payload(Path("relative.jsonl")),
            self.payload(self.codex, session_id=None),
            self.payload(self.codex, hook_event_name="Stop"),
        ):
            self.assertEqual(self.run_hook("codex", payload), b"")
        self.assertEqual(self.run_hook("unsupported", self.payload(self.codex)), b"")
        self.write(self.codex, codex_model(SOL), codex_count(350000))
        self.state.write_bytes(b"state path is a file")
        self.assertEqual(self.run_hook("codex", self.payload(self.codex)), b"")

    def test_agy_session_start_injects_pulse_and_skips_subagents_and_other_events(self) -> None:
        self.config('[project]\nname = "demo"\nplan = "TODO.md"\n')
        (self.project / "HANDOFF.md").write_text("# Handoff\n\nNext: Ship 1.9.0\n", encoding="utf-8")
        event = json.dumps(
            {
                "conversationId": "conv-1",
                "rootConversationId": "conv-1",
                "cwd": str(self.project),
                "hookEventName": "SessionStart",
                "modelName": "gemini-4-neon-medium",
            }
        ).encode("utf-8")
        out = json.loads(self.run_hook("agy", event))
        self.assertIn("injectSteps", out)
        self.assertNotIn("hookSpecificOutput", out)
        self.assertNotIn("systemMessage", out)
        text = out["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("HANDOFF.md", text)

        # Flatlined Pulse appends notice inside injectSteps (no top-level systemMessage).
        buf = StringIO()
        fake_stdin = type("S", (), {"buffer": type("B", (), {"read": lambda _, _n: event})()})()
        with (
            patch.object(context_hook, "_pulse_line", return_value=("Pulse: flatlined", True)),
            patch.object(sys, "stdin", fake_stdin),
            patch.object(context_hook, "_emit", side_effect=lambda data: buf.write(json.dumps(data))),
        ):
            context_hook.command(["agy"])
        flat = json.loads(buf.getvalue())
        self.assertNotIn("systemMessage", flat)
        self.assertIn("flatlined", flat["injectSteps"][0]["systemMessage"]["systemMessage"])

        # Subagent session (rootConversationId != conversationId) is ignored.
        subagent = json.dumps(
            {
                "conversationId": "conv-child",
                "rootConversationId": "conv-1",
                "cwd": str(self.project),
                "hookEventName": "SessionStart",
            }
        ).encode("utf-8")
        self.assertEqual(self.run_hook("agy", subagent), b"")

        # Non-SessionStart events are silent no-ops for agy.
        other = json.dumps(
            {
                "conversationId": "conv-1",
                "rootConversationId": "conv-1",
                "cwd": str(self.project),
                "hookEventName": "PreInvocation",
            }
        ).encode("utf-8")
        self.assertEqual(self.run_hook("agy", other), b"")

        # context observed handles agy cleanly without error.
        code, stdout, stderr = run_cli("context", "observed", "--tool", "agy", "--json")
        self.assertEqual((code, stderr), (0, ""))
        self.assertEqual(json.loads(stdout), [])
