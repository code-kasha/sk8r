"""
Written by: GPT-6.3 Astra
Reviewed by: Claude Opus 5.6, Gemini 4 Neon, Claude Opus 5.6, Gemini 4 Neon, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-28
Docs: src/sk8r/docs/code/trucks/t3.md
"""

import json
import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from sk8r.crewmate.store import ConversationMap, project_map
from sk8r.trucks.t3 import settlement_status
from sk8r.trucks.t3.bridge import Bridge
from sk8r.trucks.t3.crewmate import plan
from sk8r.trucks.t3.history import execute, thread_uri


class ConsultationSafetyTests(unittest.TestCase):
    def test_pending_reads_accepted_legacy_receipt_without_migration(self):
        with TemporaryDirectory() as tmp:
            history = ConversationMap(Path(tmp) / "map.sqlite3")
            path = history.path.with_suffix(".t3.sqlite3")
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("CREATE TABLE invitations(token, receipt, link, task, answered)")
                db.execute("INSERT INTO invitations VALUES('a','{}','[A](t3-thread://v2/e/a)','t',0)")
            original = path.read_bytes()
            self.assertEqual(Bridge(history).run("pending")[0]["state"], "accepted")
            self.assertEqual(path.read_bytes(), original)

    @patch.dict(os.environ, T3CODE_THREAD_ID="here")
    def test_preflight_and_current_thread_change_stop_dispatch(self):
        with TemporaryDirectory() as tmp, patch("sk8r.trucks.t3.bridge.prepare_wrap_up") as prepare:
            host = Mock()
            host.t3_thread_list.return_value = {"currentThreadId": "here"}
            for expected in (None, "", "foreign"):
                with self.assertRaises(ValueError):
                    Bridge.wrap_up(host, Path(tmp), expected_thread_id=expected)
            prepare.assert_not_called()
            prepare.return_value = {"handoff_id": "saved", "arguments": {"action": "settle"}}
            host.t3_thread_list.side_effect = [
                {"currentThreadId": "here"},
                {"currentThreadId": "other"},
            ]
            with self.assertRaisesRegex(RuntimeError, "saved"):
                Bridge.wrap_up(host, Path(tmp), expected_thread_id="here")
            host.t3_thread_organize.assert_not_called()

    @patch.dict(os.environ, T3CODE_THREAD_ID="")
    def test_foreign_receipt_cannot_confirm_settlement(self):
        self.assertEqual(
            settlement_status({"settlesWhenTurnEnds": True}, expected_thread_id="here"),
            "settlement_scheduled_unverified",
        )
        receipt = {"threadId": "here", "settlesWhenTurnEnds": True}
        self.assertEqual(
            settlement_status(receipt, expected_thread_id="here"), "settlement_scheduled"
        )
        for response in (
            receipt,
            {"structuredContent": receipt},
            {"threadId": "here", "structuredContent": receipt},
        ):
            with self.assertRaises(ValueError):
                settlement_status(response, expected_thread_id="elsewhere")
            with self.assertRaises(ValueError):
                settlement_status(response)

    def test_single_link_and_exact_catalog_search(self):
        with self.assertRaises(ValueError):
            thread_uri(r"[Title\\](https://example.org) \[Real](t3-thread://v2/local/id)")
        good = r"[Review C:\work \[new\]](t3-thread://v2/local/id)"
        self.assertEqual(thread_uri(good), "t3-thread://v2/local/id")
        with self.assertRaisesRegex(ValueError, "searched"):
            plan(
                "@sol why?", "Test", good, "Detail", providers=[], searched=json.loads('"console"')
            )

    def test_history_follows_project_but_stops_at_nested_checkout(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sk8r.toml").touch()
            child = root / "src"
            child.mkdir()
            self.assertEqual(project_map(root), project_map(child))
            (child / ".git").touch()
            self.assertNotEqual(project_map(root), project_map(child))

    def test_isolated_invitation_keeps_opaque_id_and_bounded_answer(self):
        with TemporaryDirectory() as tmp:
            history = ConversationMap(Path(tmp) / "map.sqlite3")
            bridge = Bridge(history)
            provider = {
                "providerInstanceId": "local",
                "models": [{"id": "demo"}],
                "canRunChildTask": True,
            }
            (job,) = bridge.run(
                "invite",
                catalog={"inheritedProviderInstanceId": "local", "providers": [provider]},
                message_id="m1",
                request="@demo thoughts?",
                topic="Review",
                origin="[Root](t3-thread://v2/local/root)",
                context="Selected patch",
            )
            dispatch = job["dispatch"]
            self.assertEqual(
                (dispatch["isolation"], dispatch["runtimeMode"]), ("worktree", "inherit")
            )
            token = job["token"]
            bridge.run("sending", token=token)
            link = r"[Review C:\work](t3-thread://v2/local/command%3Aexample)"
            result = dict(
                dispatch["target"],
                childThreadId="command%3Aexample",
                taskId="t",
                status="starting",
                link=link,
            )
            bridge.run("accepted", token=token, result=result)
            link = "[Renamed](t3-thread://v2/local/command%3Aexample)"
            result["link"] = link
            bridge.run("accepted", token=token, result=result)
            with self.assertRaises(ValueError):
                execute(history, "reply", link=link, contribution=" " * 2001)
            for blank in (None, " " * 2001):
                bridge.run(
                    "complete", token=token, result=dict(result, status="completed", summary=blank)
                )
                self.assertFalse(bridge.run("pending"))
                self.assertIsNone(history.find()[0]["contribution"])
            bridge.run(
                "complete", token=token, result=dict(result, status="completed", summary="x" * 2300)
            )
            self.assertEqual(bridge.run("pending"), [])
            (row,) = history.find()
            self.assertEqual(row["link"], link)
            self.assertLessEqual(len(row["contribution"]), 2000)
            self.assertTrue(row["contribution"].endswith("[Full answer in T3]"))
            followup = {"link": link, "message": "Why?", "message_id": "m2"}
            with self.assertRaises(ValueError):
                bridge.run("resume", live={"link": link, "threadId": "command:example"}, **followup)
            live = {"link": link, "threadId": result["childThreadId"]}
            args = bridge.run("resume", live=live, **followup)
            self.assertEqual(args["threadId"], "command%3Aexample")
            bridge.run(
                "delivered",
                token=args["clientRequestId"],
                result={"threadId": args["threadId"], "delivery": "started"},
            )
            self.assertEqual(bridge.run("pending"), [])
