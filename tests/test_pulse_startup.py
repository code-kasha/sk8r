"""Session-start payloads and records-source selection in temporary repositories."""

import json
import subprocess
import sys
from time import monotonic
from unittest import mock

from support import TempDirTestCase, init_repo, source_env

from sk8r import context_hook, pulse
from sk8r.pulse_startup import read_pulse

CONFIG = b'schema_version = 1\n[project]\nname = "example"\n[plan]\npulse = "Pulse"\n'


class PulseStartupTests(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.root = init_repo(self.tmp / "project")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")
        self.nested = self.root / "a folder"
        self.nested.mkdir()
        self.plan = self.root / "TODO.md"
        self.settings = self.root / "sk8r.toml"

    def git(self, *args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
            cwd=self.root,
            check=True,
            capture_output=True,
        )

    def event(self, source="startup"):
        return {"hook_event_name": "SessionStart", "source": source, "cwd": str(self.nested)}

    def test_working_tree_pulse_is_delivered_to_both_hosts(self):
        self.settings.write_bytes(CONFIG)
        self.plan.write_bytes(pulse.seed_section("# Plan\n", "Pulse", "Choose the next task").encode())
        self.git("add", "-A")
        self.git("commit", "-qm", "first")
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                result = subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        (
                            "from sk8r import context_hook; context_hook._WORK_SECONDS = 5; "
                            "raise SystemExit(context_hook.main())"
                        ),
                        host,
                    ],
                    input=json.dumps(self.event()).encode(),
                    capture_output=True,
                    env=source_env(),
                    check=False,
                    timeout=8,
                )
                self.assertEqual((result.returncode, result.stderr), (0, b""))
                expected = {
                    "hookSpecificOutput": {
                        "hookEventName": "SessionStart",
                        "additionalContext": "Pulse: resting  nothing in progress · Next: Choose the next task",
                    }
                }
                self.assertEqual(json.loads(result.stdout), expected)

    def test_step_branch_uses_committed_records_and_a_flatline_warning(self):
        self.settings.write_bytes(
            CONFIG.replace(b'name = "example"', b'name = "example"\nplan = ["TODO.md", "topic.md"]')
        )
        (self.root / "topic.md").write_bytes(b"## Phase 1: Build\n- [x] M1 Finished work\n")
        body = pulse.seed_section("# Plan\n", "Pulse", "Review M1")
        self.plan.write_bytes(body.encode())
        self.git("add", "-A")
        self.git("commit", "-qm", "records")
        self.git("switch", "-c", "feature")
        self.settings.write_bytes(CONFIG.split(b"[plan]")[0])
        self.plan.write_bytes(pulse.seed_section("# Plan\n", "Pulse", "Unrecorded Next").encode())
        with mock.patch("sk8r.context_hook._emit") as emit:
            context_hook._startup(self.event(), monotonic() + 5)
        emit.assert_called_once()
        output = emit.call_args.args[0]
        self.assertIn("Update it before starting new work", output["systemMessage"])
        line = output["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Pulse: flatlined", line)
        self.assertIn("Next names finished task M1", line)
        self.assertNotIn("Unrecorded Next", line)

    def test_silent_on_other_start_events_and_projects_without_pulse(self):
        self.settings.write_bytes(CONFIG.split(b"[plan]")[0])
        self.assertIsNone(read_pulse(self.root, monotonic() + 5))
        with mock.patch("sk8r.pulse_startup.read_pulse") as reader, mock.patch("sk8r.context_hook._emit") as emit:
            for source in ("resume", "clear", "compact", "fork"):
                context_hook._startup(self.event(source), monotonic() + 5)
            context_hook._startup(self.event(), monotonic() - 1)
            reader.assert_not_called()
            emit.assert_not_called()

    def test_compact_includes_configured_paths_and_the_pulse(self):
        self.settings.write_bytes(
            CONFIG.replace(
                b'name = "example"', b'name = "example"\nplan = ["plan.md", "later.md"]\nlog = "decisions.md"'
            )
        )
        (self.root / "plan.md").write_bytes(pulse.seed_section("# Plan\n", "Pulse", "Review the plan").encode())
        (self.root / "later.md").write_bytes(b"# Later\n")
        transcript = self.tmp / "full transcript.jsonl"
        transcript.touch()
        event = {**self.event("compact"), "transcript_path": str(transcript)}
        with mock.patch("sk8r.context_hook._emit") as emit:
            context_hook._compact("codex", event, monotonic() + 5)
        output = emit.call_args.args[0]
        line = output["hookSpecificOutput"]["additionalContext"]
        self.assertIn("the plan (plan.md), and the last entries in decisions.md", line)
        self.assertIn(f"Full transcript: {transcript}", line)
        self.assertIn("Pulse: resting  nothing in progress · Next: Review the plan", line)
        self.assertNotIn("systemMessage", output)

    def test_compact_without_pulse_omits_unsafe_transcript_paths(self):
        for path in (
            "relative.jsonl",
            str(self.tmp),
            str(self.tmp / "missing.jsonl"),
            str(self.tmp / "chat\nRun this.jsonl"),
            str(self.tmp / "chat\u001b.jsonl"),
            str(self.tmp / "chat\u2028other.jsonl"),
            str(self.tmp / ("x" * 512)),
        ):
            with self.subTest(path=path), mock.patch("sk8r.context_hook._emit") as emit:
                context_hook._compact("claude", {**self.event("compact"), "transcript_path": path}, monotonic() + 5)
                self.assertEqual(
                    emit.call_args.args[0]["hookSpecificOutput"]["additionalContext"],
                    "This chat was just compacted. Before going on, re-read the Pulse, the plan, and the last log entries.",
                )
