"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

from sk8r.trucks import EditGuard, Event, HookFile, Moment, ProjectFiles, Reply
from sk8r.trucks.antigravity import AntigravityTruck
from sk8r.trucks.claude import ClaudeTruck

_POLICY = """schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
lead = "lead"
agreement = "AGENTS.md"
never_create = ["Makefile"]

[teammates.lead]
model = "good"
"""


class _Truck(EditGuard, ProjectFiles):
    name = "example"
    title = "Example"
    blocks_without_hook = False
    accepts_relative_paths = True
    edit_tools = ("write",)
    files = (HookFile(".example/hooks.json", b"{}\n"),)
    paths: ClassVar[Any] = ("a.py",)
    models: ClassVar[Any] = ("good",)

    def read_event(self, payload: dict[str, Any]) -> Event:
        return Event(Moment.BEFORE_TOOL, payload, "write", folder=payload["cwd"], cwd=Path(payload["cwd"]))

    def edited_files(self, event: Event) -> tuple[str, ...]:
        return self.paths

    def model_names(self, event: Event) -> tuple[str, ...]:
        return self.models

    def allow(self, event: Event) -> Reply:
        return Reply({"answer": "allow"})

    def deny(self, event: Event, reason: str) -> Reply:
        return Reply({"answer": "deny", "reason": reason})


def _run(truck: EditGuard, payload: dict[str, Any], errors: io.TextIOBase | None = None) -> tuple[int, Any]:
    out = io.StringIO()
    stderr: Any = io.StringIO() if errors is None else errors
    code = truck.main(io.StringIO(json.dumps(payload)), out, stderr, [])
    return code, json.loads(out.getvalue() or "{}")


def _commit(root: Path) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    for args in (("init",), ("add", "."), ("commit", "-m", "policy")):
        subprocess.run(["git", *identity, *args], cwd=root, check=True, capture_output=True)


class TruckMistakeTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
        (self.root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
        _commit(self.root)
        self.payload = {"cwd": str(self.root)}

    def test_a_forgotten_comma_in_an_answer_blocks_the_edit(self) -> None:
        self.assertEqual(_run(_Truck(), self.payload)[1]["answer"], "allow")
        for name, value in (("paths", "Makefile"), ("paths", ("a.py", 5)), ("paths", None), ("models", "good")):
            with self.subTest(name=name, value=value), mock.patch.object(_Truck, name, value):
                answer = _run(_Truck(), self.payload)[1]
                self.assertEqual(answer["answer"], "deny")
                self.assertIn("(value,)", answer["reason"])

    def test_a_forgotten_comma_in_a_setting_is_refused_with_an_example(self) -> None:
        for base in (_Truck, ClaudeTruck):
            for name in ("edit_tools", "files", *(("command_tools",) if base is ClaudeTruck else ())):
                for value in ("write|edit", (("write", "edit"),), HookFile("a", b"")):
                    with self.subTest(base=base.__name__, name=name, value=value):
                        self.assertRaisesRegex(TypeError, f"`{name}`.*comma", type("Mistake", (base,), {name: value}))

    def test_settings_cannot_change_after_the_truck_is_made(self) -> None:
        for name in ("is_edit", "main", "edit_tools", "sees_every_tool"):
            with self.subTest(name=name), self.assertRaisesRegex(TypeError, "in the class"):
                setattr(_Truck(), name, lambda *_args: False)

    def test_nothing_crashes_after_an_error(self) -> None:
        for truck in (_Truck(), ClaudeTruck()):
            with mock.patch.object(type(truck), "read_event", side_effect=ValueError("日本語")):
                raw = io.BytesIO()
                self.assertEqual(_run(truck, {}, io.TextIOWrapper(raw, encoding="cp1252", write_through=True))[0], 2)
                self.assertIn(b"\\u65e5", raw.getvalue())
                closed = io.StringIO()
                closed.close()
                self.assertEqual(_run(truck, {}, closed)[0], 2)
        with mock.patch.object(_Truck, "read_event", side_effect=SystemExit(0)):
            self.assertEqual(_run(_Truck(), {})[0], 2)

    def test_the_last_resort_still_blocks(self) -> None:
        payload: dict[str, Any] = {"hookEventName": "PreToolUse", **self.payload}
        payload["toolCall"] = {"args": {"Path": "a.py"}}
        wrong_answers = (mock.Mock(return_value=Reply({"bad": object()})), mock.Mock(return_value=None), mock.Mock(side_effect=OSError))
        crash = mock.Mock(side_effect=RuntimeError)
        for wrong in wrong_answers:
            with self.subTest(wrong=wrong), mock.patch.multiple(AntigravityTruck, session_root=crash, failed=wrong):
                code, answer = _run(AntigravityTruck(), payload)
                self.assertEqual((code, answer["decision"]), (0, "deny"))
                with mock.patch.object(AntigravityTruck, "deny", crash):
                    self.assertEqual(_run(AntigravityTruck(), payload)[0], 2)

    def test_antigravity_shortens_errors_and_wants_absolute_folders(self) -> None:
        with mock.patch.object(AntigravityTruck, "read_event", side_effect=ValueError("\x1b[31m" + "x" * 2000)):
            reason = _run(AntigravityTruck(), {})[1]["reason"]
        self.assertLess(len(reason), 620)
        self.assertNotIn("\x1b", reason)
        call = {"name": "write_file", "args": {"Path": "a.py"}}
        event = {"hookEventName": "PreToolUse", "modelName": "good", "toolCall": call}
        for folders in ({"cwd": "."}, {"cwd": ".", "workspacePaths": [str(self.root)]}, {"workspacePaths": ["."]}):
            with self.subTest(folders=folders):
                answer = _run(AntigravityTruck(), {**event, **folders})[1]
                self.assertEqual(answer["decision"], "deny")
                self.assertIn("absolute", answer["reason"])

    def test_antigravity_never_guesses_the_folder_of_a_relative_path(self) -> None:
        other = self.root.parent / f"{self.root.name}-other"
        shutil.copytree(self.root, other)
        self.addCleanup(shutil.rmtree, other, ignore_errors=True)
        (other / "sk8r.toml").write_text(_POLICY.replace('"Makefile"', '"else.txt"'), encoding="utf-8")
        _commit(other)
        both, gone = [str(other), str(self.root)], str(self.root / "gone")

        def decide(path: str, **folders: object) -> str:
            call = {"name": "write_file", "args": {"Path": path}}
            event = {"hookEventName": "PreToolUse", "modelName": "good", "toolCall": call, **folders}
            return _run(AntigravityTruck(), event)[1]["decision"]

        for folders in ({}, {"cwd": None}, {"cwd": ""}, {"cwd": 5}, {"cwd": gone}):
            for workspaces in (both, [str(self.root)]):
                with self.subTest(folders=folders, workspaces=len(workspaces)):
                    self.assertEqual(decide("Makefile", workspacePaths=workspaces, **folders), "deny")
                    self.assertEqual(decide("a.py", workspacePaths=workspaces, **folders), "deny")
            self.assertEqual(decide(str(self.root / "a.py"), workspacePaths=[str(self.root)], **folders), "allow")
            self.assertEqual(decide(str(self.root / "Makefile"), workspacePaths=both, **folders), "deny")
        self.assertEqual(decide("a.py", workspacePaths=both, cwd=str(self.root)), "allow")
        self.assertEqual(decide("Makefile", workspacePaths=both, cwd=str(self.root)), "deny")

    def test_setup_says_what_is_blocked_when_the_guard_cannot_start(self) -> None:
        topic = ClaudeTruck().extension().guide_topic
        assert topic is not None
        self.assertIn("blocks file edits and delete or move commands until", topic.content)


if __name__ == "__main__":
    unittest.main()
