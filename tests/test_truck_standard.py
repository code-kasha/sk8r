"""
Written by: Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import ast
import io
import json
import os
import subprocess
import tempfile
import unicodedata
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.core.project import Project
from sk8r.trucks.antigravity import build_antigravity_extension
from sk8r.trucks.antigravity.hook import main as antigravity_main
from sk8r.trucks.claude import build_claude_extension
from sk8r.trucks.claude.hook import main as claude_main
from sk8r.trucks.codex import build_codex_extension
from sk8r.trucks.codex.hook import main as codex_main
from sk8r.trucks.opencode import build_opencode_extension
from sk8r.trucks.opencode.hook import main as opencode_main
from sk8r.trucks.shared.protected_files import GUARD_FILES

_MODEL = "test-model"
_POLICY = f"""schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
lead = "lead"
agreement = "AGENTS.md"
never_create = [".env", "sécret.txt"]

[teammates.lead]
model = "{_MODEL}"
"""


def _claude(root: Path, path: Path, model: str | None, event: str | None) -> dict[str, Any]:
    return {
        "hook_event_name": event or "PreToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": str(path)},
        "cwd": str(root),
        "model": model,
    }


def _codex(root: Path, path: Path, model: str | None, event: str | None) -> dict[str, Any]:
    patch = f"*** Begin Patch\n*** Add File: {path}\n+x\n*** End Patch"
    return {
        "hook_event_name": event or "PreToolUse",
        "tool_name": "apply_patch",
        "tool_input": {"command": patch},
        "cwd": str(root),
        "model": model,
    }


def _antigravity(root: Path, path: Path, model: str | None, event: str | None) -> dict[str, Any]:
    return {
        "hookEventName": event or "PreToolUse",
        "workspacePaths": [str(root)],
        "cwd": str(root),
        "modelName": model,
        "toolCall": {"name": "write_to_file", "args": {"TargetFile": str(path)}},
    }


def _opencode(root: Path, path: Path, model: str | None, event: str | None) -> dict[str, Any]:
    return {
        "event": event or "tool.execute.before",
        "tool": "write",
        "permission": "edit",
        "input": {"filePath": str(path)},
        "cwd": str(root),
        "worktree": str(root),
        "model": model,
    }


_Payload = Callable[[Path, Path, "str | None", "str | None"], dict[str, Any]]
_TRUCKS: dict[str, tuple[Callable[..., int], _Payload]] = {
    "antigravity": (antigravity_main, _antigravity),
    "claude": (claude_main, _claude),
    "codex": (codex_main, _codex),
    "opencode": (opencode_main, _opencode),
}

_BUILDERS = {
    "antigravity": build_antigravity_extension,
    "claude": build_claude_extension,
    "codex": build_codex_extension,
    "opencode": build_opencode_extension,
}


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _project(root: Path, policy: str = _POLICY, agreement: str = "AGENTS.md") -> Path:
    root.mkdir(parents=True)
    _git(root, "init")
    (root / "sk8r.toml").write_text(policy, encoding="utf-8")
    (root / agreement).write_text("# Agreement\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "policy")
    return root


class TruckStandardTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = _project(self.base / "outer")
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("CLAUDE_PROJECT_DIR", None)

    def _answer(
        self, truck: str, path: Path, model: str | None = _MODEL, event: str | None = None, start: bytes = b"", expected_id: str = ""
    ) -> str:
        main, build = _TRUCKS[truck]
        raw = start + json.dumps(build(self.root, path, model, event), ensure_ascii=False).encode()
        out = io.StringIO()
        with (
            mock.patch("sys.stdin", io.TextIOWrapper(io.BytesIO(raw), encoding="cp1252")),
            mock.patch("sys.stderr", io.StringIO()) as errors,
        ):
            code = main(stdout=out, argv=[])
        answer = json.loads(out.getvalue() or "{}")
        details = answer.get("hookSpecificOutput", answer)
        if expected_id:
            self.assertEqual(code, 2 if expected_id == "unavailable" and truck != "antigravity" else 0)
            reason = details.get("permissionDecisionReason") or details.get("reason") or errors.getvalue()
            self.assertTrue(reason.startswith(f"sk8r: [guard.{expected_id}]"), reason)
            self.assertIn("Agent: stop", reason)
            self.assertNotIn(str(self.root), reason)
            self.assertNotIn("boom", reason)
        if code != 0:
            return "deny" if code == 2 else f"exit {code}"
        return details.get("permissionDecision") or details.get("decision") or "allow"

    def assert_every_truck(self, expected: str, path: Path, **kwargs: Any) -> None:
        answers = {truck: self._answer(truck, path, **kwargs) for truck in _TRUCKS}
        self.assertEqual(answers, dict.fromkeys(_TRUCKS, expected))

    def test_every_truck_gives_the_same_basic_answers(self) -> None:
        self.assert_every_truck("allow", self.root / "src" / "naïve.py")
        self.assert_every_truck("deny", self.root / "a.py", model="someone-else", expected_id="unlisted_model")
        self.assert_every_truck("deny", self.root / ".env", expected_id="never_create")
        self.assert_every_truck("deny", self.root / "a.py", model=None, expected_id="missing_model")
        for name in ("sk8r.toml", "SK8R.TOML", "AGENTS.md", "agents.md", ".env", "sécret.txt", ".git/config"):
            with self.subTest(name=name):
                self.assert_every_truck("deny", self.root / name)

    @unittest.skipUnless(os.name == "nt", "Windows device paths")
    def test_every_truck_refuses_another_name_for_the_drive(self) -> None:
        drive, rest = str(self.root)[:3], str(self.root)[3:]
        volume = subprocess.run(["mountvol", drive, "/L"], check=True, capture_output=True, text=True).stdout.strip()
        self.assertTrue(Path(f"{volume}{rest}\\sk8r.toml").exists())
        for start in (volume, volume.replace("\\", "/"), "\\\\?\\GLOBALROOT\\Device\\", f"\\\\.\\{drive}"):
            for name in ("sk8r.toml", "a.py"):
                self.assert_every_truck("deny", Path(f"{start}{rest}\\{name}"))
        self.assert_every_truck("allow", Path(f"\\\\?\\{self.root}\\a.py"))

    def test_every_truck_sees_both_spellings_of_an_accent(self) -> None:
        self.assert_every_truck("deny", self.root / unicodedata.normalize("NFD", "sécret.txt"))
        inner = _project(self.root / "inner", _POLICY.replace("AGENTS.md", "règles.md"), "règles.md")
        self.assert_every_truck("deny", inner / unicodedata.normalize("NFD", "règles.md"))

    def test_every_truck_accepts_a_teammates_short_name(self) -> None:
        for shown in ("The Lead's Model", "", "  "):
            inner = _project(self.root / f"named{len(shown)}", _POLICY.replace(f'model = "{_MODEL}"', f'model = "{shown}"'))
            self.assert_every_truck("allow", inner / "a.py", model="lead")
            self.assert_every_truck("deny", inner / "a.py", model="other")
            self.assertEqual(self._answer("claude", inner / "a.py", model="[1m]"), "deny")

    def test_every_truck_fully_checks_input_with_a_byte_order_mark(self) -> None:
        mark = b"\xef\xbb\xbf"
        self.assert_every_truck("allow", self.root / "a.py", start=mark)
        self.assert_every_truck("deny", self.root / "a.py", model="someone-else", start=mark)
        for name in ("sk8r.toml", "sécret.txt"):
            self.assert_every_truck("deny", self.root / name, start=mark)

    def test_every_truck_follows_the_rules_of_a_nested_project(self) -> None:
        inner = _project(self.root / "apps" / "inner", _POLICY.replace(".env", "locked.txt"))
        self.assert_every_truck("allow", inner / "a.py")
        for name in ("sk8r.toml", "AGENTS.md", "locked.txt", *GUARD_FILES):
            with self.subTest(name=name):
                self.assert_every_truck("deny", inner / name)
        strict = _project(self.root / "strict", _POLICY.replace(_MODEL, "another-model"))
        self.assert_every_truck("deny", strict / "a.py")

    def test_every_truck_refuses_hard_links_inside_a_project(self) -> None:
        for number, name in enumerate(("sk8r.toml", "AGENTS.md", ".env", "plain.txt")):
            target = self.root / name
            if not target.exists():
                target.write_text("x\n", encoding="utf-8")
            os.link(target, self.root / f"link-{number}.txt")
            with self.subTest(name=name):
                self.assert_every_truck("deny", self.root / f"link-{number}.txt")

    def test_every_truck_refuses_another_project_and_unknown_events(self) -> None:
        other = _project(self.base / "other")
        self.assert_every_truck("deny", other / "sk8r.toml")
        self.assert_every_truck("deny", self.root / "a.py", event="SomethingNew")

    def test_outside_the_project_its_own_rules_or_the_tool_decide(self) -> None:
        other = _project(self.base / "other", _POLICY.replace(".env", "locked.txt"))
        strict = _project(self.base / "strict", _POLICY.replace(_MODEL, "another-model"))
        notes = self.base / "notes"
        notes.mkdir()
        (notes / "a.md").write_text("x\n", encoding="utf-8")
        os.link(notes / "a.md", notes / "b.md")
        cases = {
            other / "a.py": "allow",
            other / "locked.txt": "deny",
            strict / "a.py": "deny",
            notes / "new.md": "allow",
            notes / "b.md": "deny",
        }
        for path, expected in cases.items():
            for truck in _TRUCKS:
                with self.subTest(truck=truck, path=path.name):
                    self.assertEqual(self._answer(truck, path), expected)

    def test_a_chat_in_a_subfolder_still_belongs_to_the_whole_project(self) -> None:
        project = self.root
        self.root = project / "src"
        self.root.mkdir()
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", project / "loop", project], check=True, capture_output=True)
            self.assert_every_truck("deny", project / "a.py ")
        else:
            (project / "loop").symlink_to(project, target_is_directory=True)
        self.assert_every_truck("deny", project / "loop" / "a.py")
        self.assert_every_truck("deny", project / "sk8r.toml")
        self.assert_every_truck("allow", project / "a.py")

    def test_every_truck_blocks_an_edit_when_its_check_crashes(self) -> None:
        for error in (OSError("boom"), RuntimeError("boom")):
            with mock.patch("sk8r.trucks.shared.edit_guard.refuse_writes", side_effect=error):
                self.assert_every_truck("deny", self.root / "a.py", expected_id="unavailable")

    def test_every_setup_preview_tells_the_person_what_to_expect(self) -> None:
        for truck, build in _BUILDERS.items():
            project = Project(self.root, user_data={})
            self.assertTrue(project.connection.register(build()))
            preview = "\n".join(project.setup.plan_setup(mode="project").preview_lines())
            for line in (
                "What the guard does:",
                "If the guard can't start:",
                "What stays your responsibility:",
                "Take your time:",
            ):
                with self.subTest(truck=truck, line=line):
                    self.assertEqual(preview.count(line), 1)
            with self.subTest(truck=truck, limit="commands"):
                self.assertNotIn("doesn't check commands", preview)
                self.assertIn("stops the usual commands", preview)
                self.assertIn("If another command changes your project's rules", preview)
            with self.subTest(truck=truck, limit="start"):
                lets_through = truck in ("antigravity", "codex")
                self.assertEqual("lets file edits and delete or move commands through" in preview, lets_through)
                self.assertEqual("blocks file edits and delete or move commands" in preview, not lets_through)

    def test_trucks_share_code_only_through_the_shared_package(self) -> None:
        folder = Path(__file__).resolve().parents[1] / "src" / "sk8r" / "trucks"
        self.assertEqual({path.stem for path in folder.glob("*.py")}, {"__init__"})
        for truck in _TRUCKS:
            others = tuple(f"sk8r.trucks.{name}" for name in _TRUCKS if name != truck)
            for path in (folder / truck).glob("*.py"):
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                    if isinstance(node, ast.ImportFrom):
                        self.assertFalse((node.module or "").startswith(others), f"{path}: {node.module}")


if __name__ == "__main__":
    unittest.main()
