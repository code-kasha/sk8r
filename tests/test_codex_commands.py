"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), GPT-6.3 Astra, Claude Opus 5.6, GPT-6.2 Sol, Claude Sonnet 5.6, DeepSeek V4.1 Flash
Date: 2026-12-31
Docs: src/sk8r/docs/code/trucks/codex.md
"""

from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.core.project import Project
from sk8r.trucks.codex import CodexTruck, build_codex_extension
from sk8r.trucks.codex.config import (
    HOOK_COMMAND,
    HOOK_TIMEOUT_SECONDS,
    HOOKS_PATH,
    PATCH_MATCHER,
    hooks_state,
    merge_hooks,
)
from sk8r.trucks.codex.hook import main as hook_main

_POLICY = """schema_version = 1

[project]
name = "codec"
kind = "code"

[agents]
lead = "owner"
agreement = "AGENTS.md"

[teammates.owner]
model = "owner"
"""


def _git(root: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=root, capture_output=True, check=True)


def _repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q")
    (root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    (root / "build").mkdir()
    _git(root, "add", "sk8r.toml", "AGENTS.md")
    _git(root, "commit", "-q", "--no-gpg-sign", "-m", "policy")
    return root


def _ask(payload: dict[str, Any]) -> tuple[int, dict[str, Any], str]:
    out, err = io.StringIO(), io.StringIO()
    code = hook_main(io.BytesIO(json.dumps(payload).encode("utf-8")), out, err, [])
    return code, json.loads(out.getvalue() or "{}"), err.getvalue()


class CodexCommandsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = _repo(self.base / "repo")

    def _run_cmd(self, command: str, *, cwd: Path | str | None = None) -> tuple[int, dict[str, Any]]:
        payload: dict[str, Any] = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": command},
            "cwd": str(self.repo if cwd is None else cwd),
            "model": "owner",
        }
        code, reply, _ = _ask(payload)
        return code, reply

    def test_codex_checks_bash_commands_on_windows_and_posix(self) -> None:
        self.assertEqual(self._run_cmd("git status"), (0, {}))
        self.assertEqual(self._run_cmd("cd build && rm -rf *"), (0, {}))
        for bad in ("rm -rf .git", "mv sk8r.toml x.toml", "rm .codex/hooks.json"):
            with self.subTest(bad=bad):
                code, reply = self._run_cmd(bad)
                self.assertEqual(code, 0)
                self.assertEqual(reply["hookSpecificOutput"]["permissionDecision"], "deny")

        with mock.patch("sk8r.trucks.codex.truck.sys.platform", "win32"):
            for bad in (
                "Remove-Item -Recurse -Force .git",
                "Move-Item sk8r.toml x",
                "unlink sk8r.toml",
                "del/q sk8r.toml",
                "rd/s/q .git",
                "d^el sk8r.toml",
                "del^ sk8r.toml",
                "del %X%",
                "del,sk8r.toml",
                "call del %X%",
                "2>nul del/q sk8r.toml",
                "2>nul rd/s/q .git",
                "2>nul d^el sk8r.toml",
                "2>nul move/y sk8r.toml b.toml",
            ):
                with self.subTest(win_bad=bad):
                    code, reply = self._run_cmd(bad)
                    self.assertEqual(code, 0)
                    self.assertEqual(reply["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertEqual(self._run_cmd("del /q %TEMP%\\sk8r_temp_junk_file"), (0, {}))
        with mock.patch("sk8r.trucks.codex.truck.sys.platform", "linux"):
            self.assertEqual(self._run_cmd("unlink sk8r.toml")[1]["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertEqual(self._run_cmd("git status"), (0, {}))

        for bad_cwd in ("", "relative/dir", str(self.base / "missing")):
            with self.subTest(bad_cwd=bad_cwd):
                code, reply = self._run_cmd("rm -rf build", cwd=bad_cwd)
                self.assertEqual(code, 0)
                self.assertEqual(reply["hookSpecificOutput"]["permissionDecision"], "deny")
                reason = reply["hookSpecificOutput"]["permissionDecisionReason"]
                self.assertNotIn("__sk8r_unclear_cwd__", reason)
                self.assertIn("working folder is not certain", reason)
                self.assertEqual(self._run_cmd("echo ok", cwd=bad_cwd), (0, {}))

    def test_codex_windows_dual_shell_allows_harmless_powershell_and_stops_bash_deletes(self) -> None:
        harmless_ps = (
            "npm test; if ($?) { npm run build }",
            "if (!$?) { Write-Host failed }",
            "foreach ($x in 1..3) { Write-Host $x }",
            'if ($LASTEXITCODE -ne 0) { Write-Error "fail" }',
            "Get-ChildItem | ForEach-Object { $($_.Name) }",
            'cmd /c "echo $env:PATH"; if ($LASTEXITCODE -ne 0) { exit 1 }',
            'find . -name "*.py"; if ($LASTEXITCODE -ne 0) { exit 1 }',
            "Select-String 'rm -rf' src/a",
            "Write-Output 'rm -rf build'",
            "Set-Content note.txt 'use rm -rf build'",
            "sls 'mv sk8r.toml' src/a",
            "Write-Host 'rm -rf build'",
            "Add-Content note.txt 'rm -rf'",
            "New-Item note.txt -Value 'rm -rf'",
            "Out-File note.txt -InputObject 'rm -rf'",
        )
        risky_bash = (
            "rm -rf .git",
            "rm -rf $UNKNOWN",
            "r\\m -rf $UNKNOWN",
            "'r'm -rf $UNKNOWN",
            '$"rm" -rf $UNKNOWN',
            "$'\\x72m' -rf $UNKNOWN",
            "unlink $UNKNOWN",
            "shred $UNKNOWN",
            "mv $UNKNOWN out",
            'eval "$x"',
            'trap "$x" EXIT',
            'bash -c "$x"',
            "sh -c 'rm $x'",
            "echo rm .git | bash",
            "bash < /dev/stdin",
            "bash <(echo rm -rf .git)",
            "source /dev/stdin",
            ". /dev/stdin",
            "find $x -delete",
            "find . -exec rm {} +",
            "ls | xargs rm -rf",
            'env -S "$x"',
            "d=rm; $d $x",
            "d=rm; $d .git",
            "declare d=rm; $d $x",
            "local d=rm; $d $x",
            "readonly d=rm; $d $x",
            "typeset d=rm; $d $x",
            "export d=rm; $d $x",
            "declare d='rm -rf'; $d $x",
            "mytool $'rm -rf .git'",
            "mytool 'unlink $x'",
            "a=r; b=m; $a$b .git",
            "$(echo rm) .git",
            "cd $x && rm -rf build",
            "rm -rf $'\\u002egit'",
            "rm -rf $'\\u002ecodex/hooks.json'",
            "echo $(echo $'\\')'; rm sk8r.toml)",
            'cmd /c "%X%"',
            'cmd /c "echo ok" && rm -rf $x',
            'find . -name "*.py"; unlink $x',
            "Select-String 'rm -rf' src/a; rm -rf .git",
            "Select-String 'rm -rf' src/a && rm -rf $x",
            "Write-Output 'rm -rf build' | bash",
            "Set-Content note.txt 'rm -rf' && unlink $x",
        )
        with mock.patch("sk8r.trucks.codex.truck.sys.platform", "win32"):
            for ok in harmless_ps:
                with self.subTest(ok=ok):
                    self.assertEqual(self._run_cmd(ok), (0, {}), f"Blocked harmless PS: {ok!r}")
            for bad in risky_bash:
                with self.subTest(bad=bad):
                    code, reply = self._run_cmd(bad)
                    self.assertEqual(code, 0)
                    self.assertEqual(
                        reply["hookSpecificOutput"]["permissionDecision"],
                        "deny",
                        f"Allowed risky Bash on Codex Windows: {bad!r}",
                    )

    def test_codex_post_tool_use_adds_context_at_exit_zero_without_replacing_output(self) -> None:
        start = {"hook_event_name": "SessionStart", "cwd": str(self.repo)}
        self.assertEqual(_ask(start)[1]["hookSpecificOutput"]["additionalContext"], "The sk8r guard ran at chat startup.")

        post = {
            "hook_event_name": "PostToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "echo hi"},
            "cwd": str(self.repo),
        }
        self.assertEqual(_ask(post), (0, {}, ""))

        (self.repo / "AGENTS.md").write_text("# Changed\n", encoding="utf-8")
        code, reply, err = _ask(post)
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("decision", reply)
        self.assertNotIn("continue", reply)
        out = reply["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "PostToolUse")
        self.assertIn("AGENTS.md", out["additionalContext"])
        self.assertIn("Tell the user", out["additionalContext"])

        self.assertEqual(_ask(post), (0, {}, ""))

        code, session_reply, _ = _ask(start)
        self.assertEqual(code, 0)
        self.assertIn("AGENTS.md", session_reply["hookSpecificOutput"]["additionalContext"])

    def test_codex_legacy_write_only_hooks_report_outdated_and_upgrade_cleanly(self) -> None:
        handler = {"type": "command", "command": HOOK_COMMAND, "timeout": HOOK_TIMEOUT_SECONDS}
        mine = {"type": "command", "command": "team-check"}
        legacy = {
            "note": "café",
            "hooks": {
                "PreToolUse": [
                    {"matcher": "Bash", "hooks": [mine]},
                    {"matcher": PATCH_MATCHER, "hooks": [dict(handler)]},
                ],
                "SessionStart": [{"matcher": "^(startup|resume|clear|compact|fork)$", "hooks": [dict(handler)]}],
            },
        }
        raw_legacy = json.dumps(legacy, indent=4, ensure_ascii=False).replace("\n", "\r\n").encode("utf-8")
        self.assertEqual(hooks_state(raw_legacy), "outdated")

        upgraded = merge_hooks(raw_legacy)
        self.assertEqual(hooks_state(upgraded), "ready")
        self.assertIn('\r\n    "note": "café"'.encode(), upgraded)
        parsed = json.loads(upgraded)["hooks"]
        self.assertEqual(parsed["PreToolUse"][0]["hooks"], [mine])
        self.assertEqual(parsed["PreToolUse"][2]["matcher"], "^Bash$")
        self.assertEqual(parsed["PostToolUse"][0]["matcher"], "^Bash$")
        self.assertTrue(parsed["PostToolUse"][0]["hooks"][0]["async"])

        (self.repo / ".codex").mkdir()
        (self.repo / HOOKS_PATH).write_bytes(raw_legacy)
        project = Project(self.repo, user_data={})
        self.assertTrue(project.connection.register(build_codex_extension()))
        with mock.patch.object(CodexTruck, "_check_program", return_value=None):
            findings = [f for f in project.doctor.run(quick=False).findings if f.code == "codex.hooks"]
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].group, "tidy")
        self.assertIn("older version", findings[0].summary)


if __name__ == "__main__":
    unittest.main()
