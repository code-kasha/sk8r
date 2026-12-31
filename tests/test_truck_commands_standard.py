"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Opus 5.6, Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-28
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.trucks.antigravity.hook import main as antigravity_main
from sk8r.trucks.claude.hook import main as claude_main
from sk8r.trucks.codex.hook import main as codex_main
from sk8r.trucks.opencode.hook import main as opencode_main
from sk8r.trucks.shared.protected_files import GUARD_FILES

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


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _project(root: Path) -> Path:
    root.mkdir(parents=True)
    _git(root, "init", "-q")
    (root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    (root / "build").mkdir()
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "policy")
    return root


def _claude_cmd(root: Path, command: str, shell: str, cwd: str | None) -> dict[str, Any]:
    tool = "PowerShell" if shell == "powershell" else "Bash"
    return {
        "hook_event_name": "PreToolUse", "tool_name": tool,
        "tool_input": {"command": command},
        "cwd": str(root) if cwd is None else cwd,
    }


def _codex_cmd(root: Path, command: str, _shell: str, cwd: str | None) -> dict[str, Any]:
    return {
        "hook_event_name": "PreToolUse", "tool_name": "Bash",
        "tool_input": {"command": command},
        "cwd": str(root) if cwd is None else cwd,
    }


def _antigravity_cmd(root: Path, command: str, _shell: str, cwd: str | None) -> dict[str, Any]:
    args: dict[str, Any] = {"CommandLine": command}
    if cwd is not None:
        args["Cwd"] = cwd
    return {
        "hookEventName": "PreToolUse",
        "workspacePaths": [str(root)],
        "cwd": str(root),
        "toolCall": {"name": "run_command", "args": args},
    }


def _opencode_cmd(root: Path, command: str, shell: str, cwd: str | None) -> dict[str, Any]:
    shell_bin = r"C:\Program Files\PowerShell\7\pwsh.exe" if shell == "powershell" else "/bin/bash"
    return {
        "event": "shell.create.before",
        "tool": "shell",
        "input": {"command": command},
        "cwd": str(root) if cwd is None else cwd,
        "worktree": str(root),
        "shell": shell_bin,
    }


_Builder = Callable[[Path, str, str, "str | None"], dict[str, Any]]
_TRUCKS: dict[str, tuple[Callable[..., int], _Builder]] = {
    "antigravity": (antigravity_main, _antigravity_cmd),
    "claude": (claude_main, _claude_cmd),
    "codex": (codex_main, _codex_cmd),
    "opencode": (opencode_main, _opencode_cmd),
}


def _run_hook(main: Callable[..., int], payload: dict[str, Any]) -> tuple[int, dict[str, Any], str]:
    out, err = io.StringIO(), io.StringIO()
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    code = main(stdin=io.BytesIO(raw), stdout=out, stderr=err, argv=[])
    text = out.getvalue().strip()
    return code, (json.loads(text) if text else {}), err.getvalue()


class TruckCommandsStandardTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = _project(self.base / "outer")
        self.other = _project(self.base / "other")
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CLAUDE_PROJECT_DIR", None)

    def _answer(self, truck: str, command: str, *, shell: str, cwd: str | None = None) -> str:
        main, build = _TRUCKS[truck]
        code, reply, _ = _run_hook(main, build(self.root, command, shell, cwd))
        if code != 0:
            return "deny" if code == 2 else f"exit {code}"
        details = reply.get("hookSpecificOutput", reply)
        return str(details.get("permissionDecision") or details.get("decision") or "allow")

    def test_private_command_is_not_echoed(self) -> None:
        for main, build in _TRUCKS.values():
            code, reply, _ = _run_hook(main, build(self.root, "rm -rf .git PRIVATE_SENTINEL", "bash", None))
            self.assertEqual(code, 0)
            self.assertIn("[guard.protected_command_target]", str(reply))
            self.assertIn("Git history", str(reply))
            self.assertNotIn("PRIVATE_SENTINEL", str(reply))

    def assert_every_truck(self, expected: str, command: str, *, shell: str, cwd: str | None = None) -> None:
        answers = {truck: self._answer(truck, command, shell=shell, cwd=cwd) for truck in _TRUCKS}
        self.assertEqual(answers, dict.fromkeys(_TRUCKS, expected), f"command={command!r} shell={shell!r}")

    def test_every_truck_matches_on_bash_commands_on_linux(self) -> None:
        denied = [
            "rm -rf .",
            "rm -rf ..",
            f"rm -rf '{self.root.as_posix()}'",
            "rm -rf .git",
            "rm -rf .git/objects",
            "rm -rf ~",
            "rm -rf ~/",
            "rm -rf $HOME",
            f"rm -rf '{self.other.as_posix()}'",
            f"rm -rf '{(self.other / 'sk8r.toml').as_posix()}'",
            "rm -f sk8r.toml",
            "rm -f AGENTS.md",
            "mv sk8r.toml backup.toml",
            "mv .git .git.bak",
            "mv . ../moved",
            "unlink sk8r.toml",
            "shred sk8r.toml",
            "find . -name sk8r.toml -delete",
            "cd build; rm -rf *",
            "cd .. && rm -rf outer",
            "git rm sk8r.toml",
            "git rm --cached AGENTS.md",
            "git mv AGENTS.md old.md",
            "git worktree remove .",
            "git submodule foreach 'rm -rf .git'",
            "git rebase -x 'rm -rf .git' main",
            *(f"rm -f '{path}'" for path in GUARD_FILES),
            *(f"mv '{path}' backup" for path in GUARD_FILES),
        ]
        allowed = [
            "git status",
            "git diff --stat",
            "git rm -n sk8r.toml",
            "git submodule foreach 'git status'",
            "python -B -m unittest",
            "rm -rf build",
            "mv build/a.txt build/b.txt",
            "cd build && rm -rf *",
        ]
        with (
            mock.patch("sk8r.trucks.antigravity.truck.sys.platform", "linux"),
            mock.patch("sk8r.trucks.codex.truck.sys.platform", "linux"),
            mock.patch("sk8r.trucks.opencode.truck.sys.platform", "linux"),
        ):
            for cmd in denied:
                with self.subTest(cmd=cmd):
                    self.assert_every_truck("deny", cmd, shell="bash")
            for cmd in allowed:
                with self.subTest(cmd=cmd):
                    self.assert_every_truck("allow", cmd, shell="bash")

    def test_every_truck_matches_on_powershell_commands_on_windows(self) -> None:
        denied = [
            "Remove-Item -Recurse -Force .",
            "Remove-Item -Recurse -Force ..",
            f"Remove-Item -Recurse -Force '{self.root}'",
            "rm -rf .",
            "Remove-Item -Recurse -Force .git",
            "ri -r -fo .git",
            "rd /s /q .git",
            "Remove-Item -Recurse -Force ~",
            "Remove-Item -Recurse -Force $HOME",
            "Remove-Item -Recurse -Force $env:USERPROFILE",
            f"Remove-Item -Recurse -Force '{self.other}'",
            "Remove-Item sk8r.toml",
            "Remove-Item AGENTS.md",
            "Move-Item sk8r.toml backup.toml",
            "Rename-Item AGENTS.md backup.md",
            "Remove-Item FileSystem::sk8r.toml",
            r"Remove-Item Microsoft.PowerShell.Core\FileSystem::.git",
            *((r"Remove-Item '\\?\Volume{00000000-0000-0000-0000-000000000000}\sk8r.toml'",) if os.name == "nt" else ()),
            "cd build; rm -rf *",
            "Set-Location build; Remove-Item -Recurse *",
            "git rm sk8r.toml",
            "git mv AGENTS.md old.md",
            "git worktree remove .",
            "git submodule foreach 'rm -rf .git'",
            "git rebase -x 'rm -rf .git' main",
            *(f"Remove-Item '{path}'" for path in GUARD_FILES),
            *(f"Move-Item '{path}' backup" for path in GUARD_FILES),
        ]
        if os.name == "nt":
            drive, rest = str(self.root)[:3], str(self.root)[3:]
            volume = subprocess.run(["mountvol", drive, "/L"], check=True, capture_output=True, text=True).stdout.strip()
            denied.append(f"Remove-Item '{volume}{rest}\\sk8r.toml'")
        allowed = [
            "git status",
            "git rm -n sk8r.toml",
            "git submodule foreach 'git status'",
            "Remove-Item -Recurse build",
            "Move-Item build/a.txt build/b.txt",
            "Get-ChildItem src",
            "cd build && rm -rf *",
        ]
        with (
            mock.patch("sk8r.trucks.antigravity.truck.sys.platform", "win32"),
            mock.patch("sk8r.trucks.codex.truck.sys.platform", "win32"),
            mock.patch("sk8r.trucks.opencode.truck.sys.platform", "win32"),
        ):
            for cmd in denied:
                with self.subTest(cmd=cmd):
                    self.assert_every_truck("deny", cmd, shell="powershell")
            for cmd in allowed:
                with self.subTest(cmd=cmd):
                    self.assert_every_truck("allow", cmd, shell="powershell")

    def test_every_truck_refuses_deletes_when_command_cwd_is_unclear(self) -> None:
        for bad_cwd in ("relative/dir", str(self.base / "missing")):
            with self.subTest(bad_cwd=bad_cwd):
                self.assert_every_truck("deny", "rm -rf build", shell="bash", cwd=bad_cwd)
                self.assert_every_truck("allow", "echo ok", shell="bash", cwd=bad_cwd)

    def test_every_truck_delivers_rule_change_notes_without_replacing_output(self) -> None:
        for truck, (main, _) in _TRUCKS.items():
            repo = _project(self.base / f"watch-{truck}")
            starts = {
                "antigravity": {"hookEventName": "SessionStart", "cwd": str(repo), "workspacePaths": [str(repo)]},
                "claude": {"hook_event_name": "SessionStart", "cwd": str(repo)},
                "codex": {"hook_event_name": "SessionStart", "cwd": str(repo)},
                "opencode": {"event": "session.context", "cwd": str(repo), "session_id": "s1"},
            }
            afters = {
                "antigravity": {"hookEventName": "PostInvocation", "cwd": str(repo), "workspacePaths": [str(repo)]},
                "claude": {"hook_event_name": "PostToolUse", "tool_name": "Bash", "cwd": str(repo)},
                "codex": {"hook_event_name": "PostToolUse", "tool_name": "Bash", "cwd": str(repo)},
                "opencode": {"event": "tool.execute.after", "tool": "shell", "cwd": str(repo), "worktree": str(repo)},
            }
            _run_hook(main, starts[truck])
            (repo / "AGENTS.md").write_text("# Changed by command\n", encoding="utf-8")
            code, reply, err = _run_hook(main, afters[truck])
            with self.subTest(truck=truck):
                if truck == "claude":
                    self.assertEqual(code, 2)
                    self.assertIn("AGENTS.md", err)
                elif truck == "codex":
                    self.assertEqual(code, 0)
                    self.assertNotIn("decision", reply)
                    self.assertIn("AGENTS.md", reply["hookSpecificOutput"]["additionalContext"])
                elif truck == "antigravity":
                    self.assertEqual(code, 0)
                    self.assertNotIn("overwriteResult", reply)
                    self.assertIn("AGENTS.md", reply["injectSteps"][0]["systemMessage"]["systemMessage"])
                else:
                    self.assertEqual(code, 0)
                    self.assertIn("AGENTS.md", reply["context"])
                self.assertEqual(_run_hook(main, afters[truck]), (0, {}, ""))


if __name__ == "__main__":
    unittest.main()
