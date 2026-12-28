"""
Written by: GPT-6.3 Astra
Reviewed by: Gemini 4 Neon, Gemini Helium, Claude Opus 5.6, Gemini Helium, Claude Opus 5.6, Gemini Helium, Claude Opus 5.6, Gemini 4 Neon, Claude Opus 5.6, Gemini 4 Neon, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-28
Docs: src/sk8r/docs/code/trucks/t3.md
"""

import json
import os
import subprocess
import sys
import unittest
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from sk8r.crewmate.store import ConversationMap
from sk8r.handoff import HandoffService
from sk8r.trucks.shared.session_summary import session_summary
from sk8r.trucks.t3 import settlement_status
from sk8r.trucks.t3.bridge import Bridge
from sk8r.trucks.t3.crewmate import plan as build_plan

PROVIDERS = [
    {"providerInstanceId": "claudeAgent", "models": [{"id": "claude-opus-5-6"}]},
    {"providerInstanceId": "codex", "models": [{"id": "gpt-6.3-astra"}, {"id": "gpt-6.2-sol"}]},
    {"providerInstanceId": "antigravity", "models": [{"id": "gemini-4-neon"}]},
]
ALIASES = {key: ["claudeAgent", "claude-opus-5-6"] for key in ("opus", "claude")}
plan = partial(build_plan, providers=PROVIDERS, aliases=ALIASES)


class WrapUpTests(unittest.TestCase):
    def test_wrap_up_requires_verified_handoff_and_t3_receipt(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, T3CODE_THREAD_ID="here"):
            root = Path(tmp).resolve()
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            host = Mock()
            host.t3_thread_list.return_value = {"currentThreadId": "here"}
            organize = host.t3_thread_organize
            request = {"expected_thread_id": "here",
                "handoff": {
                    "from_actor": "tester", "summary": "Compare Sunday fares for two",
                    "notes": "Scope: rail only. No booking.", "next_steps": ["Report the fare"],
                },
            }
            config = root / ".sk8r/routines.toml"
            config.parent.mkdir()
            self.assertNotIn("settle", session_summary(root))
            config.write_text(
                '[wrap_up]\ntrigger = "wrap up"\n'
                'handoff = "write_and_read"\nt3 = "settle"\n', encoding="utf-8"
            )
            note = session_summary(root)
            self.assertIn("settlesWhenTurnEnds", note)
            self.assertIn("scope", note)
            self.assertNotRegex(note, r"unittest|ruff|pyright")
            with patch.dict(os.environ, T3CODE_THREAD_ID=""):
                self.assertNotIn("settle", session_summary(root))
            for text in ("why wrap up?", '"wrap up"', "do not wrap up"):
                with self.assertRaises(ValueError):
                    Bridge.wrap_up(host, root, request=text, **request)
            self.assertFalse((root / ".sk8r/handoffs").exists())
            with patch.object(HandoffService, "read", return_value=None), self.assertRaises(ValueError):
                Bridge.wrap_up(host, root, request="wrap up", **request)
            organize.assert_not_called()
            organize.return_value = {}
            with self.assertRaisesRegex(RuntimeError, "incomplete after handoff"):
                Bridge.wrap_up(host, root, request="wrap up", **request)
            organize.assert_called_once_with(action="settle")
            organize.reset_mock()
            organize.return_value = {"content": [{"type": "text", "text": '{"settlesWhenTurnEnds":true,"threadId":"here"}'}]}
            run = subprocess.run

            def git_only(args, **kwargs):
                self.assertEqual(Path(args[0]).stem.lower(), "git")
                return run(args, **kwargs)

            with patch("subprocess.run", side_effect=git_only):
                result = Bridge.wrap_up(host, root, request=" WRAP UP ", **request)
            self.assertEqual(result["status"], "settlement_scheduled")
            saved = root / ".sk8r/handoffs" / (result["handoff_id"] + ".md")
            self.assertIn("Scope: rail only. No booking.", saved.read_text(encoding="utf-8"))
            organize.assert_called_once_with(action="settle")
            failed = {"isError": True, "settlesWhenTurnEnds": True}
            for receipt in (
                failed, {"settlesWhenTurnEnds": 1}, {"structuredContent": failed},
                {"content": [{"type": "text", "text": json.dumps(failed)}]},
            ):
                with self.assertRaises(ValueError):
                    settlement_status(receipt, expected_thread_id="here")

class CrewmateTests(unittest.TestCase):
    def test_bridge_resume_retry_and_out_of_order_completion(self):
        with TemporaryDirectory() as tmp:
            history = ConversationMap(Path(tmp) / "map.sqlite3")
            bridge = Bridge(history)
            catalog = {
                "providers": [
                    dict(p, canRunChildTask=True, canRunCrossProviderChildTask=True)
                    for p in PROVIDERS
                ]
            }
            bridge.run("alias", catalog=catalog, name="buddy", pair=ALIASES["opus"])
            self.assertEqual(history.find(), [])
            host = Mock()
            host.orchestrator_capabilities.return_value = catalog
            request = {
                "message_id": "m1",
                "request": "@Buddy @Sol, why?",
                "topic": "Test",
                "origin": "[Root](t3-thread://v2/local/root)",
                "context": "Private detail",
            }
            first, second = [
                {
                    "childThreadId": n,
                    "taskId": "task-" + n,
                    "status": "starting",
                    "link": f"[Test](t3-thread://v2/local/{n})",
                }
                for n in ("a", "b")
            ]
            first.update(providerInstanceId="claudeAgent", model="claude-opus-5-6")
            second.update(providerInstanceId="codex", model="gpt-6.2-sol")
            host.delegate_task.side_effect = [TimeoutError(), second]
            a, b = Bridge(history).consult(host, **request)
            self.assertTrue(a["reconcile"])
            self.assertEqual(len(history.find()), 1)
            self.assertTrue(all(i["replay"] for i in bridge.consult(host, **request)))
            self.assertEqual(host.delegate_task.call_count, 2)
            with self.assertRaises(ValueError):
                bridge.run(
                    "complete",
                    token=a["token"],
                    result=dict(second, status="completed", summary="bad"),
                )
            with self.assertRaises(ValueError):
                bridge.run("accepted", token=a["token"], result=second)
            for item, result in ((b, second), (a, first)):
                bridge.run("accepted", token=item["token"], result=result)
                done = dict(result, status="completed", summary=result["childThreadId"])
                bridge.run("complete", token=item["token"], result=done)
                bridge.run("complete", token=item["token"], result=dict(done, summary="rephrased"))
            self.assertEqual(bridge.run("pending"), [])
            self.assertEqual(history.find(participant="Buddy")[0]["contribution"], "a")
            self.assertFalse(history.find(query="Private detail"))
            host.lookup.return_value = {"link": first["link"], "threadId": "b"}
            with self.assertRaises(ValueError):
                bridge.resume(host, first["link"], "more?", message_id="return1")
            host.t3_thread_send.assert_not_called()
            host.lookup.return_value["threadId"] = "a"
            host.t3_thread_send.return_value = {"delivery": "started", "threadId": "a"}
            bridge.resume(host, first["link"], "more?", message_id="return1")
            args = host.t3_thread_send.call_args.kwargs
            self.assertEqual(args["threadId"], "a")
            self.assertNotIn("freshContext", args)
            self.assertEqual(
                {"replay": True, "clientRequestId": args["clientRequestId"]},
                bridge.run(
                    "resume",
                    live=host.lookup.return_value,
                    link=first["link"],
                    message="more?",
                    message_id="return1",
                ),
            )
            self.assertEqual([r["participant"] for r in history.find(unvisited=True)], ["Sol"])

    def test_interrupted_group_replays_only_unsent_and_closes_failed(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            b = Bridge(ConversationMap(root / "map.db"))
            for action in ("aliases", "pending"):
                self.assertFalse(b.run(action))
            host = Mock()
            providers: list[dict] = [
                dict(p, canRunChildTask=True, canRunCrossProviderChildTask=True) for p in PROVIDERS
            ]
            host.orchestrator_capabilities.return_value = {"providers": providers}
            request = {
                "message_id": " m ",
                "origin": "[A](t3-thread://v2/local/root)",
                "request": "@Sol @Astra why?",
                "context": "private",
                "topic": "Test",
            }
            providers[1]["omittedModels"] = 1
            with self.assertRaises(ValueError):
                b.consult(host, **request)
            self.assertFalse(list(root.iterdir()))
            providers[1]["omittedModels"] = 0
            host.delegate_task.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                b.consult(host, **request)
            pending = b.run("pending")
            self.assertEqual([r["state"] for r in pending], ["sending", "reserved"])
            self.assertNotIn("private", str(pending))
            self.assertEqual(pending[0]["target"]["model"], "gpt-6.2-sol")
            with self.assertRaises(ValueError):
                b.consult(host, **dict(request, origin="[B](t3-thread://v2/local/other)"))
            host.delegate_task.side_effect = [None]
            a, c = b.consult(
                host, **dict(request, origin="[B](t3-thread://v2/local/root)", message_id="m")
            )
            self.assertTrue(a["replay"])
            self.assertEqual(c["error"], "TypeError")
            self.assertEqual(host.delegate_task.call_count, 2)
            for row in pending:
                b.run("close", token=row["token"], outcome="failed")
            self.assertFalse(b.run("pending"))
            self.assertTrue(all(x["replay"] for x in b.consult(host, **request)))

    def test_live_names_aliases_and_ambiguous_or_stale_targets(self):
        args = ("Locks", "[Design](t3-thread://v2/local/topic)", "Two writers")
        (sol,) = plan("@Sol, thoughts?", *args)
        self.assertEqual(sol["target"], {"providerInstanceId": "codex", "model": "gpt-6.2-sol"})
        providers = [*PROVIDERS, {"providerInstanceId": "other", "models": [{"id": "new-sol"}]}]
        with self.assertRaises(ValueError):
            plan("@Opus @Sol, thoughts?", *args, providers=providers)
        with self.assertRaises(ValueError):
            plan("@Sol, thoughts?", *args, aliases={"sol": ["codex", "stale-sol"]})
        (chosen,) = plan(
            "@Buddy, thoughts?", *args, providers=providers, aliases={"buddy": ["other", "new-sol"]}
        )
        self.assertEqual(chosen["target"], {"providerInstanceId": "other", "model": "new-sol"})

    def test_cli_routes_a_joined_invitation_or_rejects_the_whole_group(self):
        def run(request: str):
            payload = {
                "providers": PROVIDERS,
                "aliases": ALIASES,
                "request": request,
                "topic": "Locks",
                "origin": "[Design](t3-thread://v2/local/thread:delegated-task:command%3Aexample)",
                "context": "Two writers",
            }
            return subprocess.run(
                [sys.executable, "-B", "-m", "sk8r.trucks.t3.crewmate"],
                input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                env={
                    **os.environ,
                    "PYTHONIOENCODING": "cp1252",
                    "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
                },
                check=False,
                capture_output=True,
            )

        result = run("@Opus and @Neon, café — thoughts?")
        self.assertEqual(result.returncode, 0, result.stderr)
        jobs = json.loads(result.stdout)
        self.assertEqual([job["title"] for job in jobs], ["Locks · Opus", "Locks · Neon"])
        self.assertTrue(all(job["task"].endswith("Question: café — thoughts?") for job in jobs))
        rejected = run("@Opus and @unknown, thoughts?")
        self.assertNotEqual(rejected.returncode, 0)
        self.assertEqual(rejected.stdout, b"")

    def test_siblings_share_only_the_selected_context_and_can_branch_again(self):
        parent = "[Design](t3-thread://v2/local/design)"
        child = "[Locks](t3-thread://v2/local/locks)"
        opus, neon = plan(
            "@Claude, @OPUS @Neon: Does @Astra need a lock?", "Locks", parent, "Two writers"
        )
        self.assertEqual(
            opus["target"], {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-6"}
        )
        self.assertIn("Neon", str(neon["title"]))
        self.assertEqual(opus["task"], neon["task"])
        self.assertIn(parent, str(opus["task"]))
        self.assertIn("Does @Astra need a lock?", str(opus["task"]))
        (nested,) = plan("@Astra, why?", "Retries", child, "Lock failed")
        self.assertIn(child, str(nested["task"]))
        self.assertNotIn(parent, str(nested["task"]))
        self.assertNotIn("Two writers", str(nested["task"]))

    def test_no_partial_or_implicit_invites(self):
        parent = "[Topic](t3-thread://v2/local/topic)"
        for separator in (": ", "\n"):
            (job,) = plan(f"@Opus{separator}and @Neon said hi", "Locks", parent, "Two writers")
            self.assertTrue(str(job["task"]).endswith("Question: and @Neon said hi"))
        self.assertEqual(len(plan("@Opus &@Neon, thoughts?", "Locks", parent, "Two writers")), 2)
        for message in ("@Opus @missing help", "Ask @Neon", "@Opus", "@Claude.example help"):
            with self.subTest(message=message), self.assertRaises(ValueError):
                plan(message, "Locks", "[Topic](t3-thread://v2/local/topic)", "Two writers")
        with self.assertRaises(ValueError):
            plan("@Opus help", "Locks", "[Topic](https://example.org)", "Two writers")

    def test_provenance_requires_one_link_and_one_line(self):
        parent = "[Topic](t3-thread://v2/local/topic)"
        for topic, origin in (
            ("Locks", "[Click](https://example.org) " + parent),
            ("Locks", "[ ](t3-thread://v2/local/topic)"),
            ("Locks\n", parent),
            ("Locks\r\n", parent),
        ):
            with self.subTest(topic=topic, origin=origin), self.assertRaises(ValueError):
                plan("@Opus help", topic, origin, "Two writers")
