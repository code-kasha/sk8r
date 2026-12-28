"""
Written by: GPT-6.3 Astra
Reviewed by: Claude Opus 5.6, Gemini 4 Neon, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-28
Docs: src/sk8r/docs/code/crewmate.md
"""

import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from sk8r.core.project import Project
from sk8r.crewmate.store import ConversationMap, project_map
from sk8r.handoff import open_handoff_service
from sk8r.trucks.t3.bridge import Bridge
from sk8r.trucks.t3.history import execute


class WorktreeTests(unittest.TestCase):
    @patch.dict(os.environ, T3CODE_THREAD_ID="example")
    def test_subproject_handoff_and_resume_survive_worktree_removal(self):
        with TemporaryDirectory() as tmp, patch.object(Path, "home", return_value=Path(tmp)):
            main = Path(tmp).resolve() / "main"
            child = main.parent / "linked"
            main.mkdir()

            def git(*args):
                return subprocess.check_output(
                    [
                        "git",
                        "-c",
                        "user.name=Test",
                        "-c",
                        "user.email=test@example.com",
                        "-c",
                        "commit.gpgsign=false",
                        *args,
                    ],
                    cwd=main,
                    text=True,
                ).strip()

            git("init", "-q")
            for root in (main, main / "sub"):
                (root / ".sk8r").mkdir(parents=True)
                (root / ".sk8r/routines.toml").write_text(
                    '[wrap_up]\ntrigger="wrap up"\nhandoff="write_and_read"\nt3="settle"\n',
                    encoding="utf-8",
                )
                (root / "sk8r.toml").write_text("[project]\n", encoding="utf-8")
            git("add", ".")
            git("commit", "-qm", "base")
            git("worktree", "add", "-q", "-b", "review", str(child))
            git("-C", str(child), "commit", "--allow-empty", "-qm", "review head")
            head = git("-C", str(child), "rev-parse", "HEAD")
            sub = child / "sub"
            link = "[Nested](t3-thread://v2/local/nested)"
            execute(
                ConversationMap(project_map(sub)),
                "remember",
                origin="[A](t3-thread://v2/local/a)",
                link=link,
                topic="Review",
                question="Why?",
                participant="B",
            )
            self.assertFalse(ConversationMap(project_map(main)).find())
            host = Mock()
            host.t3_thread_list.return_value = {"currentThreadId": "example"}
            host.t3_thread_organize.return_value = {"settlesWhenTurnEnds": True}

            def wrap(folder):
                return Bridge.wrap_up(
                    host,
                    folder,
                    expected_thread_id="example",
                    request="wrap up",
                    handoff={"from_actor": "tester", "summary": "Review", "next_steps": ["Check"]},
                )

            config = main / "sub/sk8r.toml"
            config.write_text("[project]\nshare_handoffs=true\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "storage differs"):
                wrap(sub)
            host.t3_thread_organize.assert_not_called()
            config.write_text("[project]\n", encoding="utf-8")
            saved = [wrap(child), wrap(sub)]
            git("worktree", "remove", str(child))
            for folder, result in zip((main, main / "sub"), saved, strict=True):
                self.assertEqual(Path(result["handoff_project"]), folder)
                handoff = open_handoff_service(Project.open(folder)).read(result["handoff_id"])
                self.assertEqual((handoff.branch, handoff.head_commit), ("review", head))
            bridge = Bridge(ConversationMap(project_map(main / "sub")))
            args = bridge.run(
                "resume",
                link=link,
                live={"link": link, "threadId": "nested"},
                message_id="return",
                message="Why?",
            )
            self.assertEqual(args["threadId"], "nested")

    def test_nested_invitation_survives_worktree_removal(self):
        with TemporaryDirectory() as tmp, patch.object(Path, "home", return_value=Path(tmp)):
            main = Path(tmp) / "main"
            main.mkdir()
            child = Path(tmp) / "review copy"

            def git(*args):
                subprocess.run(
                    [
                        "git",
                        "-c",
                        "user.name=Test",
                        "-c",
                        "user.email=test@example.com",
                        "-c",
                        "commit.gpgsign=false",
                        *args,
                    ],
                    cwd=main,
                    check=True,
                    capture_output=True,
                )

            git("init")
            git("commit", "--allow-empty", "-m", "base")
            git("worktree", "add", "--detach", str(child))
            root, first, nested = [
                f"[{n}](t3-thread://v2/local/{n})" for n in ("root", "first", "nested")
            ]
            catalog = {
                "inheritedProviderInstanceId": "local",
                "providers": [
                    {
                        "providerInstanceId": "local",
                        "canRunChildTask": True,
                        "models": [{"id": "model"}],
                    }
                ],
            }
            original = ConversationMap(project_map(main, legacy=True))
            execute(
                original,
                "remember",
                origin=root,
                link=first,
                topic="First",
                question="Why?",
                participant="A",
            )
            Bridge(original).run("alias", name="buddy", pair=["local", "model"], catalog=catalog)
            old = ConversationMap(project_map(child, legacy=True))
            execute(
                old,
                "remember",
                origin=root,
                link=first,
                topic="Old",
                question="When?",
                participant="B",
            )
            bridge = Bridge(ConversationMap(project_map(child)))
            invite = {
                "catalog": catalog,
                "message_id": "m1",
                "request": "@buddy thoughts?",
                "origin": first,
                "context": "Selected changes",
                "topic": "Second",
            }
            (job,) = bridge.run("invite", **invite)
            token = job["token"]
            bridge.run("sending", token=token)
            bridge.run(
                "accepted",
                token=token,
                result=dict(
                    job["dispatch"]["target"],
                    childThreadId="nested",
                    link=nested,
                    taskId="t",
                    status="running",
                ),
            )
            self.assertEqual(old.find()[0]["topic"], "Old")
            git("worktree", "remove", str(child))
            history = ConversationMap(project_map(main))
            parent = Bridge(history)
            self.assertTrue(parent.run("invite", **invite)[0]["replay"])
            self.assertEqual(parent.run("pending")[0]["token"], token)
            parent.run(
                "complete",
                token=token,
                result={"taskId": "t", "status": "completed", "summary": "OK"},
            )
            rows = execute(history, "tree", link=root)
            assert isinstance(rows, list)
            self.assertEqual([r["link"] for r in rows], [first, nested])
            args = parent.run(
                "resume",
                live={"link": nested, "threadId": "nested"},
                link=nested,
                message="Why?",
                message_id="m2",
            )
            self.assertEqual(args["threadId"], "nested")
            other = Path(tmp) / "other"
            git("clone", "--local", str(main), str(other))
            self.assertFalse(ConversationMap(project_map(other)).find())
