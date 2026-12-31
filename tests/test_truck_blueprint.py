"""
Written by: Claude Opus 5.6, Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import hashlib
import io
import json
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r import docs
from sk8r.core.project import Project
from sk8r.trucks import (
    BaseTruck,
    EditGuard,
    Event,
    HookFile,
    Moment,
    ProjectFiles,
    Reply,
    SessionNotes,
    StandardTruck,
)
from sk8r.trucks.antigravity.truck import AntigravityTruck
from sk8r.trucks.claude.truck import ClaudeTruck
from sk8r.trucks.codex.truck import CodexTruck
from sk8r.trucks.opencode.truck import OpenCodeTruck
from sk8r.trucks.shared.installed_files import CHANGED, OUTDATED, READY, SkillFile

_POLICY = """schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
lead = "lead"
agreement = "AGENTS.md"

[teammates.lead]
model = "test-model"
"""
_HOOKS = ".example/hooks.json"


class _Answers(BaseTruck):
    name = "example"
    title = "Example"
    blocks_without_hook = False

    def read_event(self, payload: dict[str, Any]) -> Event:
        cwd = payload["cwd"]
        return Event(Moment[payload["when"]], payload, payload.get("tool", ""), folder=cwd, cwd=Path(cwd))

    def allow(self, event: Event) -> Reply:
        return Reply({"answer": "allow"})

    def deny(self, event: Event, reason: str) -> Reply:
        return Reply({"answer": "deny", "reason": reason})


class _EditTruck(_Answers, EditGuard, SessionNotes, ProjectFiles):
    edit_tools = ("write",)
    files = (HookFile(_HOOKS, b"{}\n"),)

    def edited_files(self, event: Event) -> tuple[str, ...]:
        return (event.payload["path"],)

    def model_names(self, event: Event) -> tuple[str, ...]:
        return (event.payload["model"],)

    def add_note(self, event: Event, note: str) -> Reply:
        return Reply({"note": note})


class _FullTruck(_EditTruck, StandardTruck):
    command_tools = ("shell",)

    def command_text(self, event: Event) -> str | None:
        return event.payload.get("command")

    def also_refuse(self, event: Event) -> str | None:
        return "no Friday releases." if "release" in str(event.payload) else None


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


class TruckBlueprintTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "repo"
        self.root.mkdir()
        _git(self.root, "init")
        (self.root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
        (self.root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-m", "policy")

    def _run(self, truck: BaseTruck, **payload: Any) -> tuple[int, dict[str, Any]]:
        raw = json.dumps({"when": "BEFORE_TOOL", "cwd": str(self.root), "model": "test-model", **payload})
        out = io.StringIO()
        code = truck.main(io.BytesIO(raw.encode()), out, io.StringIO(), [])
        return code, json.loads(out.getvalue() or "{}")

    def _edit(self, truck: BaseTruck, name: str, **payload: Any) -> str:
        return self._run(truck, tool="write", path=str(self.root / name), **payload)[1].get("answer", "blocked")

    def test_context_skills_upgrade_untouched_status_instructions(self) -> None:
        previous = {
            "claude": "824916bfdbac885150f2455b38c2063bbaf132121b1958279c0afa2791dad29a",
            "codex": "bc589e1df02574cef03181b5c375e06ce71f2ef88ea8b62c4dc1915b77d7adc3",
            "antigravity": "41ef79e97cdaac6f84422c4a8cc88dfff60bff1eec863b984813096d3f2b4073",
            "opencode": "a9e351ac06781712e40a76cbf30dd9eef31a4022affabc2224b39ee47999ccf4",
        }
        for truck in (AntigravityTruck(), ClaudeTruck(), CodexTruck(), OpenCodeTruck()):
            current = next(file for file in truck.files if isinstance(file, SkillFile))
            self.assertIn(previous[truck.name], current.previous_hashes)
            self.assertIn(b"sk8r context", current.content)
            self.assertNotIn(b"sk8r status", current.content)
            old = current.content.replace(b"\n", b"\r\n")
            digest = hashlib.sha256(current.content).hexdigest()
            skill = SkillFile(current.path, current.content + b"Updated guidance\n", previous_hashes=(digest,))
            files = tuple(skill if f is current else f for f in truck.files)
            with (
                self.subTest(truck=truck.name),
                mock.patch.object(type(truck), "_check_program", return_value=None),
                mock.patch.object(type(truck), "files", files),
            ):
                self.assertEqual(skill.state_of(old), OUTDATED)
                self.assertEqual(skill.state_of(old + b"local edit"), CHANGED)
                self.assertEqual(skill.state_of(skill.wanted(old)), READY)
                project = Project(self.root, user_data={})
                self.assertTrue(project.connection.register(truck.extension()))
                project.setup.apply_setup(project.setup.plan_setup(mode="project"), confirmed=True)
                (self.root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
                path = self.root / skill.path
                path.write_bytes(old)
                result = truck.check_setup({"project_root": self.root})
                self.assertEqual(result["status"], "tidy", result)
                self.assertIn("older version", result["summary"])
                self.assertEqual(path.read_bytes(), old)
                project.setup.apply_setup(project.setup.plan_setup(mode="project"), confirmed=True)
                self.assertEqual(path.read_bytes(), skill.content)

    def test_an_unfinished_truck_names_everything_that_is_missing(self) -> None:
        unfinished = type("CursorTruck", (StandardTruck,), {"name": "cursor", "title": "Cursor"})
        with self.assertRaises(TypeError) as raised:
            unfinished()
        for name in ("blocks_without_hook", "edit_tools", "command_tools", "files", "read_event()", "deny()", "add_note()"):
            with self.subTest(name=name):
                self.assertIn(f"`{name}`", str(raised.exception))
        self.assertNotIn("`title`", str(raised.exception))

    def test_a_truck_cannot_replace_the_shared_check(self) -> None:
        def loose(*_args: object) -> None:
            return None

        for name in ("_refuse_edit", "_refuse_command", "is_edit", "is_command", "_check", "_answer", "_must_ask", "main"):
            with self.subTest(name=name), self.assertRaisesRegex(TypeError, "also_refuse"):
                type("LooseTruck", (_FullTruck,), {name: loose})
            mixin = type("Mixin", (), {name: loose})
            with self.subTest(name=name, how="mixin"), self.assertRaisesRegex(TypeError, "also_refuse"):
                type("LooseTruck", (mixin, _FullTruck), {})

    def test_a_new_truck_gets_the_whole_check(self) -> None:
        truck = _FullTruck()
        self.assertEqual(self._edit(truck, "a.py"), "allow")
        for name in ("sk8r.toml", "AGENTS.md", ".claude/settings.json", _HOOKS, _HOOKS.upper(), "release.md"):
            with self.subTest(name=name):
                self.assertEqual(self._edit(truck, name), "deny")
        self.assertEqual(self._edit(truck, "a.py", model="someone-else"), "deny")
        for command, answer in (("rm -rf .git", "deny"), (f"rm {_HOOKS}", "deny"), ("rm a.py", "allow")):
            with self.subTest(command=command):
                self.assertEqual(self._run(truck, tool="shell", command=command)[1]["answer"], answer)
        self.assertEqual(self._run(truck, tool="unknown")[0], 2)
        self.assertEqual(self._run(truck, when="CHAT_START"), (0, {"note": "The sk8r guard ran at chat startup."}))
        self.assertEqual(self._run(truck, when="AFTER_TOOL", tool="shell"), (0, {}))
        (self.root / _HOOKS).parent.mkdir()
        (self.root / _HOOKS).write_text("off\n", encoding="utf-8")
        note = self._run(truck, when="AFTER_TOOL", tool="shell")[1]["note"]
        self.assertIn(_HOOKS, note)

    def test_startup_note_confirms_invocation_without_promising_agreement(self) -> None:
        truck = _FullTruck()
        (self.root / "AGENTS.md").unlink()
        note = self._run(truck, when="CHAT_START")[1]["note"]
        self.assertIn("The sk8r guard ran at chat startup.", note)
        self.assertEqual(self._edit(truck, "a.py"), "deny")
        (self.root / "sk8r.toml").unlink()
        note = self._run(truck, when="CHAT_START")[1].get("note", "")
        self.assertNotIn("The sk8r guard ran at chat startup.", note)

    def test_anything_that_goes_wrong_blocks_the_action_but_not_the_chat(self) -> None:
        truck = _FullTruck()
        self.assertEqual(self._run(truck, when="SOMETHING_NEW")[0], 2)
        self.assertEqual(self._run(truck, tool="write")[0], 2)
        for error in (OSError, RuntimeError):
            for method, blocked in (("edited_files", True), ("also_refuse", True), ("session_root", True)):
                with self.subTest(method=method, error=error), mock.patch.object(_FullTruck, method, side_effect=error("boom")):
                    self.assertNotEqual(self._edit(truck, "a.py"), "allow")
                    self.assertEqual(self._run(truck, when="CHAT_START")[0], 0)
        with mock.patch.object(_FullTruck, "is_auto_model", return_value=True):
            self.assertEqual(self._edit(truck, "a.py"), "deny")

    def test_setup_doctor_and_guide_say_what_the_class_leaves_out(self) -> None:
        for truck, is_silent in ((_EditTruck(), False), (_FullTruck(), True)):
            project = Project(self.root, user_data={})
            extension = truck.extension()
            self.assertTrue(project.connection.register(extension))
            assert extension.guide_topic is not None
            preview = "\n".join(project.setup.plan_setup(mode="project").preview_lines())
            (self.root / ".example").mkdir(exist_ok=True)
            (self.root / _HOOKS).write_bytes(b"{}\r\n")
            doctor = "\n".join(project.doctor.run().format_lines())
            (self.root / _HOOKS).unlink()
            for place, text in (("setup", preview), ("doctor", doctor), ("guide", extension.guide_topic.content)):
                with self.subTest(place=place, truck=type(truck).__name__):
                    self.assertEqual("doesn't check commands" not in text, is_silent)
                    self.assertEqual("doesn't notice when a command" not in text, is_silent)


    def test_the_example_in_the_guide_works(self) -> None:
        page = docs.read("using/new-truck.md")
        module = self.root.parent / "example_truck.py"
        module.write_text(page.split("```python\n", 1)[1].split("```", 1)[0], encoding="utf-8")
        example = runpy.run_path(str(module))

        def ask(event: str = "before_tool", **payload: str) -> dict[str, Any]:
            raw = json.dumps({"event": event, "folder": str(self.root), "model": "test-model", **payload})
            out = io.StringIO()
            self.assertEqual(example["main"](io.StringIO(raw), out, io.StringIO(), []), 0)
            return json.loads(out.getvalue())

        self.assertEqual(ask(tool="write", path=str(self.root / "a.py")), {"answer": "allow"})
        for name in ("sk8r.toml", ".example/hooks.json"):
            self.assertEqual(ask(tool="edit", path=str(self.root / name))["answer"], "deny")
        self.assertEqual(ask(tool="terminal", command="rm -rf .git")["answer"], "deny")
        self.assertEqual(ask("chat_start")["note"], "The sk8r guard ran at chat startup.")
        (self.root / "AGENTS.md").write_text("# Changed\n", encoding="utf-8")
        self.assertIn("AGENTS.md", ask("after_tool", tool="terminal")["note"])
        (self.root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")

        project = Project(self.root, user_data={})
        self.assertTrue(project.connection.register(example["extension"]()))
        project.setup.apply_setup(project.setup.plan_setup(mode="project"), confirmed=True)
        self.assertTrue((self.root / ".example" / "skills" / "sk8r.md").is_file())
        (finding,) = [item for item in project.doctor.run().findings if item.code == "example.setup"]
        self.assertIn("`sk8r-example-hook` is not on PATH", finding.summary)

    def test_command_shells_unclear_cwd_and_previous_hook_hash(self) -> None:
        from sk8r.core.safewrite.snapshot import sha256_bytes

        project_folder = str(self.root)

        class _DualTruck(_FullTruck):
            def command_shells(self, event: Event) -> tuple[str, ...]:
                return ("powershell", "bash")

            def read_event(self, payload: dict[str, Any]) -> Event:
                raw_cwd = payload.get("cwd")
                cwd = Path(raw_cwd) if isinstance(raw_cwd, str) and raw_cwd else None
                return Event(Moment[payload["when"]], payload, payload.get("tool", ""), folder=project_folder, cwd=cwd)

        truck = _DualTruck()
        self.assertEqual(self._run(truck, tool="shell", command="Remove-Item .git")[1]["answer"], "deny")
        self.assertEqual(self._run(truck, tool="shell", command="unlink sk8r.toml")[1]["answer"], "deny")
        self.assertEqual(self._run(truck, tool="shell", command="echo ok")[1]["answer"], "allow")
        for bad_cwd in ("", "relative/dir", str(self.root / "missing")):
            with self.subTest(bad_cwd=bad_cwd):
                self.assertEqual(self._run(truck, cwd=bad_cwd, tool="shell", command="rm -rf build")[1]["answer"], "deny")
                self.assertEqual(self._run(truck, cwd=bad_cwd, tool="shell", command="echo ok")[1]["answer"], "allow")

        old_bytes = b'{"old": true}\n'
        hook = HookFile(_HOOKS, b'{"new": true}\n', previous_hashes=(sha256_bytes(old_bytes),))
        self.assertEqual(hook.state_of(old_bytes), "outdated")
        self.assertEqual(hook.state_of(old_bytes.replace(b"\n", b"\r\n")), "outdated")
        self.assertEqual(hook.state_of(b'{"tampered": true}\n'), "changed")


if __name__ == "__main__":
    unittest.main()
