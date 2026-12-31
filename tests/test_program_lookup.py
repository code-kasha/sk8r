"""
Written by: Claude Opus 5.6, Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Gemini Helium (Medium)
Date: 2026-12-25
Docs: src/sk8r/docs/code/core/programs.md
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from unittest import mock

from sk8r.core.connection import Extension
from sk8r.core.git import CoreGit
from sk8r.core.programs import find_program
from sk8r.core.project import Project
from sk8r.guard import check_guard
from sk8r.trucks.antigravity import build_antigravity_extension
from sk8r.trucks.claude import build_claude_extension
from sk8r.trucks.codex import build_codex_extension
from sk8r.trucks.opencode import build_opencode_extension
from sk8r.trucks.opencode.config import HOOK_COMMAND as OPENCODE_HOOK
from sk8r.trucks.opencode.config import PLUGIN_CONTENT

_POLICY = 'schema_version = 1\n[project]\nname = "demo"\nkind = "code"\n[agents]\nlead = "lead-model"\n[teammates.lead-model]\nmodel = "lead-model"\n'
_TRUCKS: tuple[tuple[str, Callable[[], Extension]], ...] = (
    ("sk8r-antigravity-hook", build_antigravity_extension),
    ("sk8r-claude-hook", build_claude_extension),
    ("sk8r-codex-hook", build_codex_extension),
    ("sk8r-opencode-hook", build_opencode_extension),
)
_GIT = shutil.which("git") or "git"
_NODE = shutil.which("node")
_CALL_PLUGIN_BATCH = """
import { readFileSync } from "node:fs"
import { pathToFileURL } from "node:url"
const plugin = (await import(pathToFileURL(process.argv[1]).href)).default
const cases = JSON.parse(readFileSync(0, "utf8"))
const results = []
for (const c of cases) {
  process.chdir(c.start)
  process.env.PATH = c.path
  if (c.home !== undefined) { process.env.HOME = c.home; process.env.USERPROFILE = c.home }
  let before
  await plugin.setup({
    location: { directory: c.project, project: { directory: c.project } },
    session: { hook: async () => {} },
    tool: { hook: async (name, fn) => { if (name === "execute.before") before = fn } },
  })
  try { await before({ tool: "write", input: { path: "a.py" } }); results.push("") }
  catch (error) { results.push(String(error.message)) }
}
process.stdout.write(JSON.stringify(results))
"""


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run([_GIT, *identity, *args], cwd=cwd, check=True, capture_output=True)


def _stand_in(folder: Path, name: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        shutil.copyfile(Path(os.environ["SYSTEMROOT"]) / "System32" / "hostname.exe", folder / f"{name}.exe")
        return
    script = folder / name
    script.write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
    script.chmod(0o755)


def _link_folder(link: Path, target: Path) -> None:
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


class ProgramLookupTests(unittest.TestCase):
    _tpl_dir: tempfile.TemporaryDirectory[str]
    _repo_tpl: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls._tpl_dir = tempfile.TemporaryDirectory()
        cls._repo_tpl = Path(cls._tpl_dir.name).resolve() / "repo"
        cls._repo_tpl.mkdir()
        _git(cls._repo_tpl, "init", "-q")
        (cls._repo_tpl / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
        (cls._repo_tpl / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
        _git(cls._repo_tpl, "add", "-A")
        _git(cls._repo_tpl, "commit", "-q", "--allow-empty", "-m", "policy")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tpl_dir.cleanup()

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "repo"
        shutil.copytree(self._repo_tpl, self.root)
        self.elsewhere = self.base / "elsewhere"
        self.elsewhere.mkdir()
        self.addCleanup(os.chdir, Path.cwd())
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("NoDefaultCurrentDirectoryInExePath", None)
        self.tools = str(Path(_GIT).parent)

    def _commit(self, message: str) -> None:
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "--allow-empty", "-m", message)

    def _places(self, name: str) -> dict[str, list[str]]:
        inside = self.root / "node_modules" / ".bin"
        outside = self.base / "outside"
        for folder in (self.root, inside, outside):
            _stand_in(folder, name)
        _link_folder(self.base / "into-project", inside)
        _link_folder(self.root / "out-of-project", outside)
        _link_folder(self.base / "through-project", self.root / "out-of-project")
        return {
            "current folder": [],
            "empty and relative entries": ["", os.curdir, os.path.join("node_modules", ".bin")],
            "project folder": [str(self.root)],
            "folder in the project": [str(inside)],
            "link into the project": [str(self.base / "into-project")],
            "link out of the project": [str(self.root / "out-of-project")],
            "link through the project": [str(self.base / "through-project")],
        }

    def test_git_calls_use_the_installed_git(self) -> None:
        places = self._places("git")
        for place, entries in places.items():
            for start in (self.root, self.elsewhere):
                with self.subTest(place=place, start=start.name):
                    os.environ["PATH"] = os.pathsep.join([*entries, self.tools])
                    os.chdir(start)
                    found = find_program("git", project=self.root)
                    self.assertIsNotNone(found)
                    assert found is not None
                    self.assertEqual(Path(found).parent, Path(self.tools))
        for place in ("project folder", "link through the project"):
            os.environ["PATH"] = os.pathsep.join([*places[place], self.tools])
            os.chdir(self.root)
            with mock.patch("sk8r.core.git.runner.subprocess.run", side_effect=subprocess.run) as run:
                repo = CoreGit.discover(self.root)
                self.assertEqual(repo.info.root, self.root)
                self.assertTrue(repo.has_commits())
                decision = check_guard(self.root, model="lead-model", target_path="a.py")
            self.assertTrue(decision.allowed, decision.reason)
            self.assertEqual({Path(call.args[0][0]).parent for call in run.call_args_list}, {Path(self.tools)})

    def test_only_the_project_has_git(self) -> None:
        for place, entries in self._places("git").items():
            with self.subTest(place=place):
                os.environ["PATH"] = os.pathsep.join(entries)
                os.chdir(self.root)
                decision = check_guard(self.root, model="lead-model", target_path="a.py")
                self.assertEqual((decision.allowed, decision.code), (False, "no_git_baseline"))
                with mock.patch("sk8r.core.git.runner.subprocess.run") as run, self.assertRaisesRegex(
                    Exception, "isn't on PATH"
                ):
                    CoreGit.discover(self.root)
                run.assert_not_called()

    def test_truck_checks_skip_a_hook_program_from_the_project(self) -> None:
        for _, build in _TRUCKS:
            project = Project(self.root, user_data={})
            self.assertTrue(project.connection.register(build()))
            project.setup.apply_setup(project.setup.plan_setup(mode="project"), confirmed=True)
        places = [self._places_for_truck(command) for command, _ in _TRUCKS]
        self._commit("setup")
        os.chdir(self.root)
        for (command, build), entries_by_place in zip(_TRUCKS, places, strict=True):
            for place, entries in entries_by_place.items():
                with self.subTest(command=command, place=place):
                    os.environ["PATH"] = os.pathsep.join([*entries, self.tools])
                    result = build().checks[0].run({"project_root": self.root})
                    self.assertEqual(result["status"], "broken")
                    self.assertIn("PATH", result["summary"])
                    self.assertIn("outside this project", result["summary"])

    def _places_for_truck(self, command: str) -> dict[str, list[str]]:
        inside = self.root / "node_modules" / ".bin"
        for folder in (self.root, inside):
            _stand_in(folder, command)
        return {"current folder": [], "folder in the project": [str(inside)]}

    @unittest.skipUnless(_NODE, "Node.js is not available on PATH")
    def test_opencode_plugin_skips_a_hook_program_from_the_project(self) -> None:
        plugin = self.base / "plugin.mjs"
        plugin.write_bytes(PLUGIN_CONTENT)
        deep = self.root / "packages" / "app"
        deep.mkdir(parents=True)
        cases: list[dict[str, str]] = []
        expected: list[tuple[str, str, bool]] = []
        for place, entries in self._places(OPENCODE_HOOK).items():
            for start in (self.root, self.elsewhere):
                for last, missing in ((self.tools, True), (str(self.base / "outside"), False)):
                    cases.append({"start": str(start), "project": str(deep), "path": os.pathsep.join([*entries, last])})
                    expected.append((place, start.name, missing))
        for (place, start_name, missing), missed in zip(expected, self._run_plugin_batch(plugin, cases), strict=True):
            with self.subTest(place=place, start=start_name, missing=missing):
                self.assertEqual(missed, missing)

    def _assert_both_batch(
        self, plugin: Path, checks: list[tuple[Path | str, Path, bool]], *, home: Path | None = None
    ) -> None:
        cases: list[dict[str, str]] = []
        for entry, start, found in checks:
            os.chdir(start)
            os.environ["PATH"] = str(entry)
            self.assertEqual(find_program(OPENCODE_HOOK, project=self.root) is not None, found)
            case = {"start": str(start), "project": str(self.root), "path": str(entry)}
            if home is not None:
                case["home"] = str(home)
            cases.append(case)
        for (entry, start, found), missed in zip(checks, self._run_plugin_batch(plugin, cases), strict=True):
            with self.subTest(entry=str(entry), start=start.name):
                self.assertEqual(not missed, found)

    @unittest.skipUnless(_NODE, "Node.js is not available on PATH")
    def test_python_and_the_plugin_agree_on_the_project(self) -> None:
        plugin = self.base / "plugin.mjs"
        plugin.write_bytes(PLUGIN_CONTENT)
        outer = self.base / "outer"
        _stand_in(outer / "tools", OPENCODE_HOOK)
        inner = outer / "inner"
        (inner / ".git").mkdir(parents=True)
        (outer / "sk8r.toml").write_text("", encoding="utf-8")
        self._assert_both_batch(plugin, [(outer / "tools", inner, True)])
        gone = self.base / "gone"
        gone.mkdir()
        _link_folder(outer / ".git", gone)
        gone.rmdir()
        self._assert_both_batch(plugin, [(outer / "tools", inner, False)])

    @unittest.skipUnless(_NODE and os.name == "nt", "Only Windows has paths without a drive")
    def test_an_entry_without_a_drive_is_skipped(self) -> None:
        plugin = self.base / "plugin.mjs"
        plugin.write_bytes(PLUGIN_CONTENT)
        tools = self.base / "tools"
        _stand_in(tools, OPENCODE_HOOK)
        without_drive = str(tools)[len(tools.drive):]
        self._assert_both_batch(plugin, [(tools, self.elsewhere, True), (without_drive, self.elsewhere, False), (without_drive.replace("\\", "/"), self.elsewhere, False)])

    @unittest.skipUnless(_NODE, "Node.js is not available on PATH")
    def test_a_project_in_the_home_folder_itself(self) -> None:
        plugin = self.base / "plugin.mjs"
        plugin.write_bytes(PLUGIN_CONTENT)
        tools, outside = self.root / ".local" / "bin", self.base / "outside"
        for folder in (self.root, tools, outside):
            _stand_in(folder, OPENCODE_HOOK)
        _link_folder(self.root / "out-of-home", outside)
        _link_folder(self.base / "through-home", self.root / "out-of-home")
        _link_folder(self.base / "into-home", self.root)
        _link_folder(self.base / "into-tools", tools)
        os.environ.update({"HOME": str(self.root), "USERPROFILE": str(self.root)})
        skipped = [self.root, self.root / "out-of-home", *(self.base / name for name in ("through-home", "into-home"))]
        checks: list[tuple[Path | str, Path, bool]] = [
            (folder, start, folder not in skipped)
            for start in (self.root, self.elsewhere)
            for folder in (*skipped, tools, self.base / "into-tools", outside)
        ]
        self._assert_both_batch(plugin, checks, home=self.root)

    def _run_plugin_batch(self, plugin: Path, cases: list[dict[str, str]]) -> list[bool]:
        done = subprocess.run(
            [str(_NODE), "--input-type=module", "-e", _CALL_PLUGIN_BATCH, str(plugin)],
            input=json.dumps(cases), capture_output=True, text=True, check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        messages: list[str] = json.loads(done.stdout)
        for msg in messages:
            self.assertIn("this write is blocked", msg)
        return ["isn't on PATH outside this project" in msg for msg in messages]


if __name__ == "__main__":
    unittest.main()
