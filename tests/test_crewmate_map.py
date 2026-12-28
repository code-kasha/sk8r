"""
Written by: GPT-6.3 Astra
Reviewed by: Claude Opus 5.6, Gemini Helium, Claude Opus 5.6, Gemini 4 Neon, Claude Opus 5.6, Gemini 4 Neon, DeepSeek V4.1 Flash (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/crewmate.md
"""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.crewmate.store import ConversationMap
from sk8r.trucks.t3.bridge import Bridge
from sk8r.trucks.t3.crewmate import plan
from sk8r.trucks.t3.history import execute


class MapTests(unittest.TestCase):
    def test_private_directory_allows_ancestor_alias_but_rejects_final_link(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / "long trusted directory name"
            base.mkdir()
            alias = root / "alias"
            if os.name == "nt":
                import ctypes

                buf = ctypes.create_unicode_buffer(32768)
                self.assertTrue(ctypes.windll.kernel32.GetShortPathNameW(str(base), buf, len(buf)))
                alias = Path(buf.value)
            else:
                alias.symlink_to(base, target_is_directory=True)
            db = ConversationMap(alias / "private" / "map.db")
            fields = {"origin": "[Root](t3-thread://v2/a/root)", "link": "[Test](t3-thread://v2/a/test)",
                      "topic": "Test", "question": "Why?", "participant": "Sol"}
            execute(db, "remember", **fields)
            self.assertTrue((base / "private" / "map.db").exists())
            linked = root / "linked"
            if os.name == "nt":
                import _winapi

                _winapi.CreateJunction(str(base / "private"), str(linked))
            else:
                linked.symlink_to(base / "private", target_is_directory=True)
            with self.assertRaises(ValueError):
                ConversationMap(linked / "map.db").find()
            empty = ConversationMap(linked / "empty.db")
            for action in ("pending", "aliases"):
                with self.assertRaisesRegex(ValueError, "Unsafe private directory"):
                    Bridge(empty).run(action)
            (base / "private" / "empty.db").touch()
            with self.assertRaisesRegex(ValueError, "Unsafe private directory"):
                empty.find()
            with self.assertRaisesRegex(ValueError, "Unsafe private directory"):
                execute(empty, "remember", **fields)

    def test_rejected_first_link_leaves_search_empty(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "map.db"
            db = ConversationMap(path)
            link = "[Design](t3-thread://v2/local/design)"
            with self.assertRaises(ValueError):
                execute(
                    db,
                    "remember",
                    origin=link,
                    link=link,
                    participant="Sol",
                    question="Why?",
                    topic="Locks",
                )
            self.assertEqual(db.find(), [])
            self.assertFalse(path.exists())
            path.touch()
            self.assertEqual(db.find(), [])

    def test_fresh_process_recovers_only_the_selected_project_without_creating_tasks(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            project = root / "project"
            project.mkdir()
            other = root / "other"
            other.mkdir()
            env = {
                **os.environ,
                "USERPROFILE": folder,
                "HOME": folder,
                "PYTHONIOENCODING": "cp1252",
                "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
            }

            def run(payload, cwd=project):
                result = subprocess.run(
                    [sys.executable, "-B", "-m", "sk8r.trucks.t3.history"],
                    cwd=cwd,
                    env=env,
                    input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    capture_output=True,
                    check=True,
                )
                return json.loads(result.stdout)

            parent = "[Design](t3-thread://v2/local/design)"
            child = "[Locks](t3-thread://v2/local/locks)"
            self.assertEqual(run({"action": "search"}), [])
            self.assertFalse((root / ".sk8r-crewmate").exists())
            (job,) = plan(
                "@Helium why?",
                "Locks",
                parent,
                "PRIVATE BACKGROUND",
                tracked=True,
                providers=[
                    {"providerInstanceId": "antigravity", "models": [{"id": "gemini-helium"}]}
                ],
            )
            receipt = job["history"]
            assert isinstance(receipt, dict)
            run(dict(receipt, link=child))
            run({"action": "reply", "link": child, "contribution": "Avoid stale writes — café"})
            (row,) = run(
                {"action": "search", "query": "STALE", "participant": "helium", "unvisited": True}
            )
            self.assertEqual(row["parent_link"], parent)
            self.assertEqual(row["question"], "why?")
            self.assertEqual(row["contribution"], "Avoid stale writes — café")
            self.assertNotIn("PRIVATE BACKGROUND", str(row))
            run({"action": "visit", "link": child})
            self.assertFalse(run({"action": "search", "unvisited": True}))
            self.assertFalse(run({"action": "search"}, other))
            self.assertEqual(list(project.iterdir()), [])

    def test_out_of_order_branches_retries_and_cycles(self):
        with TemporaryDirectory() as folder:
            db = ConversationMap(Path(folder) / "history.db")
            a, b, c, d = [f"[{n}](t3-thread://v2/local/{n})" for n in "abcd"]

            def remember(parent, child):
                execute(
                    db,
                    "remember",
                    origin=parent,
                    link=child,
                    participant="Neon",
                    question="Why?",
                    topic="Locks",
                )

            remember(b, c)
            remember(a, b)
            remember(a, d)
            remember(a, b)
            with self.assertRaises(ValueError):
                remember(c, a)
            with self.assertRaises(ValueError):
                remember(d, b)

            def links(action, link):
                rows = execute(db, action, link=link)
                assert isinstance(rows, list)
                return [r["link"] for r in rows]

            self.assertEqual(links("origin", c), [b, c])
            self.assertEqual(links("tree", a), [b, c, d])
            self.assertEqual(links("tree", b), [b, c])
            execute(db, "reply", link=b, contribution="First")
            with self.assertRaises(ValueError):
                execute(db, "reply", link=b, contribution="Replacement")
            self.assertEqual(db.find(query="First")[0]["link"], b)
