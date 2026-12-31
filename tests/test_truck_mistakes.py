"""
Written by: Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-30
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

from sk8r.core.errors import UnsafePathError
from sk8r.core.project import Project
from sk8r.trucks import Blocked, EditGuard, Event, HookFile, Moment, ProjectFiles, Reply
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


class _LegacyMixin:
    missing_model = ("PRIVATE_MODEL", "PRIVATE_HINT")
    failure_note = "PRIVATE_TEMPLATE {kind}: {detail}"


class _LegacyTruck(_LegacyMixin, _Truck):
    unsafe_target = "PRIVATE_TEMPLATE {reason}"

    def doctor_notes(self, root: Path) -> tuple[str, ...]:
        return ("Keep the existing note.",)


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

    def test_only_none_means_no_objection_from_also_refuse(self) -> None:
        with mock.patch.object(_Truck, "also_refuse", return_value=None) as rule:
            self.assertEqual(_run(_Truck(), self.payload), (0, {"answer": "allow"}))
            fallback = "The guard denied this action."
            custom = "Migration requires approval."
            for text, expected in (("", fallback), ("   ", fallback), ("\x1b[31m\u061c", fallback), (custom, fallback)):
                with self.subTest(text=text):
                    rule.return_value = text
                    code, reply = _run(_Truck(), self.payload)
                    self.assertEqual((code, reply["answer"]), (0, "deny"))
                    self.assertIn("[guard.denied]", reply["reason"])
                    self.assertIn(expected, reply["reason"])

    def test_custom_refusal_text_requires_concrete_truck_opt_in(self) -> None:
        class Trusted(_Truck):
            allow_custom_refusal_text = True

        class Derived(Trusted):
            pass

        for truck, visible in ((_Truck(), False), (Trusted(), True), (Derived(), False)):
            for method in ("read_event", "also_refuse"):
                error = Blocked("PRIVATE_TEXT", message_id="guard.unsafe_target", details={"target": "PRIVATE.txt"})
                with self.subTest(truck=truck.name, method=method), mock.patch.object(type(truck), method, side_effect=error):
                    reply = _run(truck, self.payload)[1]
                    self.assertEqual(reply["answer"], "deny")
                    self.assertIn("[guard.unsafe_target]", reply["reason"])
                    self.assertEqual("PRIVATE_TEXT" in reply["reason"], visible)
                    self.assertEqual("PRIVATE.txt" in reply["reason"], visible)
            with mock.patch.object(type(truck), "also_refuse", return_value="PRIVATE_TEXT"):
                reply = _run(truck, self.payload)[1]
                self.assertEqual(reply["answer"], "deny")
                self.assertEqual("PRIVATE_TEXT" in reply["reason"], visible)

    def test_catalogue_failure_keeps_agent_guidance(self) -> None:
        with (
            mock.patch("sk8r.trucks.shared.explanations._guard_summaries", side_effect=RuntimeError("PRIVATE")),
            mock.patch.object(_Truck, "read_event", side_effect=Blocked("PRIVATE")),
        ):
            reply = _run(_Truck(), self.payload)[1]
        self.assertEqual(reply["answer"], "deny")
        self.assertIn("[guard.unavailable]", reply["reason"])
        self.assertIn("Agent: stop, report this, and don't work around it.", reply["reason"])
        self.assertNotIn("PRIVATE", reply["reason"])

    def test_path_error_identifier_does_not_authorize_private_text(self) -> None:
        for method in ("read_event", "edited_files"):
            error = UnsafePathError("PRIVATE_TEXT", message_id="guard.unsafe_target")
            with mock.patch.object(_Truck, method, side_effect=error):
                reply = _run(_Truck(), self.payload)[1]
                self.assertIn("[guard.unsafe_target]", reply["reason"])
                self.assertNotIn("PRIVATE_TEXT", reply["reason"])

    def test_legacy_templates_never_render_in_hook_replies(self) -> None:
        truck = _LegacyTruck()
        self.assertEqual(_run(truck, self.payload), (0, {"answer": "allow"}))
        with mock.patch.object(_LegacyTruck, "edited_files", side_effect=OSError("PRIVATE_PATH")):
            code, reply = _run(truck, self.payload)
            self.assertEqual((code, reply["answer"]), (0, "deny"))
            self.assertIn("[guard.unsafe_target]", reply["reason"])
            self.assertNotIn("PRIVATE", reply["reason"])
        errors = io.StringIO()
        with mock.patch.object(_LegacyTruck, "read_event", side_effect=ValueError("PRIVATE_DETAIL")):
            self.assertEqual(_run(truck, self.payload, errors), (2, {}))
        self.assertIn("[guard.unavailable]", errors.getvalue())
        self.assertNotIn("PRIVATE", errors.getvalue())

    def test_doctor_reports_legacy_templates_without_changing_setup_status(self) -> None:
        project = Project(self.root, user_data={})
        self.assertTrue(project.connection.register(_LegacyTruck().extension()))
        hook = self.root / ".example/hooks.json"
        hook.parent.mkdir()
        for content, group in ((None, "tidy"), (b"{}\n", None), (b"changed", "broken")):
            if content is not None:
                hook.write_bytes(content)
            with self.subTest(group=group), mock.patch.object(_LegacyTruck, "_check_program", return_value=None):
                report = project.doctor.run()
                groups = [f.group for f in report.findings if f.code == "example.setup"]
                self.assertEqual(groups, [group] if group else [])
                notes = " ".join(n.text for n in report.notes if n.code == "example.setup")
                self.assertEqual(notes.count("missing_model"), 1)
                self.assertIn("failure_note", notes)
                self.assertIn("failure_reason()", notes)
                self.assertIn("unsafe_target", notes)
                self.assertIn("Blocked(", notes)
                self.assertNotIn("PRIVATE", notes)
                self.assertEqual("Keep the existing note." in notes, content is not None)

    def test_settings_cannot_change_after_the_truck_is_made(self) -> None:
        for name in ("is_edit", "main", "edit_tools", "sees_every_tool"):
            with self.subTest(name=name), self.assertRaisesRegex(TypeError, "in the class"):
                setattr(_Truck(), name, lambda *_args: False)

    def test_nothing_crashes_after_an_error(self) -> None:
        for truck in (_Truck(), ClaudeTruck()):
            with mock.patch.object(type(truck), "read_event", side_effect=ValueError("日本語")):
                raw = io.BytesIO()
                self.assertEqual(_run(truck, {}, io.TextIOWrapper(raw, encoding="cp1252", write_through=True))[0], 2)
                self.assertNotIn(b"\\u65e5", raw.getvalue())
                self.assertIn(b"[guard.unavailable]", raw.getvalue())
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
