"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Opus 5.6, GPT-6.2 Sol
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/antigravity.md
"""

from __future__ import annotations

import io
import json
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.core.project import Project
from sk8r.trucks.antigravity import AntigravityTruck, build_antigravity_extension
from sk8r.trucks.antigravity.config import PLUGIN_HOOKS_REL, PLUGIN_MANIFEST_REL
from sk8r.trucks.antigravity.hook import main as hook_main

_POLICY = """schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
lead = "gemini-4-neon"
agreement = "AGENTS.md"

[teammates.gemini-4-neon]
model = "gemini-4-neon"
"""


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    (root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    (root / "build").mkdir()
    _git(root, "add", "sk8r.toml", "AGENTS.md")
    _git(root, "commit", "-q", "-m", "policy")
    return root


def _ask(payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    out = io.StringIO()
    code = hook_main(stdin=io.BytesIO(json.dumps(payload).encode("utf-8")), stdout=out, stderr=io.StringIO(), argv=[])
    return code, json.loads(out.getvalue() or "{}")


class AntigravityCommandsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = _repo(self.base / "repo")

    def _run_cmd(self, command: str, *, cwd: Path | str | None = None, cmd_cwd: Any = ...) -> dict[str, Any]:
        args: dict[str, Any] = {"CommandLine": command}
        if cmd_cwd is not ...:
            args["Cwd"] = cmd_cwd
        payload: dict[str, Any] = {
            "hookEventName": "PreToolUse",
            "workspacePaths": [str(self.repo)],
            "modelName": "gemini-4-neon",
            "toolCall": {"name": "run_command", "args": args},
        }
        if cwd is not None:
            payload["cwd"] = str(cwd)
        code, reply = _ask(payload)
        self.assertEqual(code, 0)
        return reply

    def test_antigravity_checks_run_command_with_cwd_and_os_shell(self) -> None:
        self.assertEqual(self._run_cmd("git status", cwd=self.repo), {"decision": "allow"})
        self.assertEqual(self._run_cmd("rm -rf .git", cwd=self.repo)["decision"], "deny")
        self.assertEqual(self._run_cmd("mv sk8r.toml x.toml", cwd=self.repo)["decision"], "deny")
        self.assertEqual(self._run_cmd("cd build && rm -rf *", cwd=self.repo), {"decision": "allow"})

        other = _repo(self.base / "other")
        self.assertEqual(self._run_cmd("rm -rf sk8r.toml", cwd=self.repo, cmd_cwd=str(other))["decision"], "deny")
        self.assertEqual(self._run_cmd("rm -rf build", cwd=self.repo, cmd_cwd="relative/dir")["decision"], "deny")
        self.assertEqual(
            self._run_cmd("rm -rf build", cwd=self.repo, cmd_cwd=str(self.base / "missing"))["decision"], "deny"
        )
        self.assertEqual(self._run_cmd("echo ok", cwd=self.repo, cmd_cwd="relative/dir"), {"decision": "allow"})
        self.assertEqual(self._run_cmd("rm -rf build", cwd=None)["decision"], "deny")

        with mock.patch("sk8r.trucks.antigravity.truck.sys.platform", "win32"):
            self.assertEqual(self._run_cmd("Remove-Item -Recurse -Force .git", cwd=self.repo)["decision"], "deny")
            self.assertEqual(self._run_cmd("Remove-Item FileSystem::sk8r.toml", cwd=self.repo)["decision"], "deny")
            self.assertEqual(
                self._run_cmd('if ($env:CI -eq "true") { Write-Output "ci" }', cwd=self.repo),
                {"decision": "allow"},
            )
        with mock.patch("sk8r.trucks.antigravity.truck.sys.platform", "linux"):
            self.assertEqual(self._run_cmd("unlink sk8r.toml", cwd=self.repo)["decision"], "deny")
            self.assertEqual(self._run_cmd("find . -name sk8r.toml -delete", cwd=self.repo)["decision"], "deny")

    def test_antigravity_post_invocation_notices_rule_changes_without_overwrite(self) -> None:
        start = {"hookEventName": "SessionStart", "cwd": str(self.repo), "workspacePaths": [str(self.repo)]}
        self.assertEqual(_ask(start)[1]["injectSteps"][0]["systemMessage"]["systemMessage"], "The sk8r guard ran at chat startup.")

        post = {
            "hookEventName": "PostInvocation",
            "invocationNum": 1,
            "initialNumSteps": 4,
            "cwd": str(self.repo),
            "workspacePaths": [str(self.repo)],
        }
        self.assertEqual(_ask(post), (0, {}))

        (self.repo / "AGENTS.md").write_text("# Edited\n", encoding="utf-8")
        code, reply = _ask(post)
        self.assertEqual(code, 0)
        self.assertNotIn("overwriteResult", reply)
        note = reply["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("AGENTS.md", note)
        self.assertIn("Tell the user", note)

        self.assertEqual(_ask(post), (0, {}))

        code, session_reply = _ask(start)
        self.assertEqual(code, 0)
        self.assertIn("AGENTS.md", session_reply["injectSteps"][0]["systemMessage"]["systemMessage"])

    def test_antigravity_manifest_upgrade_distinguishes_local_edits(self) -> None:
        project = Project(self.repo, user_data={})
        self.assertTrue(project.connection.register(build_antigravity_extension()))
        policy = self.repo / "sk8r.toml"
        committed = policy.read_bytes()
        project.setup.apply_setup(project.setup.plan_setup(mode="project"), confirmed=True)
        policy.write_bytes(committed)
        path = self.repo / PLUGIN_MANIFEST_REL
        current = path.read_bytes()
        manifest = json.loads(current)
        self.assertEqual(manifest["homepage"], "https://github.com/code-kasha/sk8r/tree/main/src/sk8r/docs")
        manifest["homepage"] = "https://github.com/code-kasha/sk8r-docs"
        previous = (json.dumps(manifest, indent=2) + "\n").encode()
        self.assertRegex(manifest.pop("version"), r"^\d+\.\d+\.\d+$")
        old = (json.dumps(manifest, indent=2) + "\n").encode()
        with mock.patch.object(AntigravityTruck, "_check_program", return_value=None):
            for data, group in ((old + b" ", "broken"), (previous, "tidy"), (old.replace(b"\n", b"\r\n"), "tidy")):
                path.write_bytes(data)
                findings = [f for f in project.doctor.run().findings if f.code == "antigravity.plugin"]
                self.assertEqual([f.group for f in findings], [group], findings)
                self.assertEqual(path.read_bytes(), data)
        project.setup.apply_setup(project.setup.plan_setup(mode="project"), confirmed=True)
        self.assertEqual(path.read_bytes(), current)

    def test_antigravity_legacy_hooks_report_outdated_and_upgrade_cleanly(self) -> None:
        project = Project(self.repo, user_data={})
        self.assertTrue(project.connection.register(build_antigravity_extension()))
        plan = project.setup.plan_setup(mode="project")
        project.setup.apply_setup(plan, confirmed=True)
        _git(self.repo, "add", "sk8r.toml")
        _git(self.repo, "commit", "-q", "--allow-empty", "-m", "setup")

        hooks_path = self.repo / PLUGIN_HOOKS_REL
        for command in ("sk8r-antigravity-hook", "sk8r-agy-hook"):
            handler = {"type": "command", "command": command, "timeout": 15}
            matcher = "write_file|edit_file|replace_file_content|multi_replace_file_content|write_to_file"
            legacy_hooks = {
                "sk8r": {"PreToolUse": [{"matcher": matcher, "hooks": [handler]}], "SessionStart": [handler]}
            }
            hooks_path.write_text(json.dumps(legacy_hooks, indent=2) + "\n", encoding="utf-8")
            with self.subTest(command=command), mock.patch.object(AntigravityTruck, "_check_program", return_value=None):
                findings = [f for f in project.doctor.run(quick=False).findings if f.code == "antigravity.plugin"]
                self.assertEqual([f.group for f in findings], ["tidy"])
                self.assertIn("older version", findings[0].summary)
            with self.subTest(missing=command), mock.patch(
                "sk8r.trucks.shared.project_files.find_program", return_value=None, create=True
            ):
                findings = [f for f in project.doctor.run(quick=False).findings if f.code == "antigravity.plugin"]
                self.assertEqual([f.group for f in findings], ["broken"])
                self.assertIn(f"`{command}` is not on PATH", findings[0].summary)

        upgrade = project.setup.plan_setup(mode="project")
        project.setup.apply_setup(upgrade, confirmed=True)
        installed = json.loads(hooks_path.read_text(encoding="utf-8"))
        self.assertEqual(len(installed["sk8r"]["PreToolUse"]), 2)
        self.assertEqual(installed["sk8r"]["PreToolUse"][1]["matcher"], "run_command")
        self.assertIn("PostInvocation", installed["sk8r"])
        with mock.patch.object(AntigravityTruck, "_check_program", return_value=None):
            self.assertEqual([f for f in project.doctor.run(quick=False).findings if f.code == "antigravity.plugin"], [])

    def test_the_old_hook_name_still_starts_the_guard(self) -> None:
        scripts = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
        names = scripts["project"]["scripts"]
        self.assertEqual(names["sk8r-agy-hook"], names["sk8r-antigravity-hook"])


if __name__ == "__main__":
    unittest.main()
