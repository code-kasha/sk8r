"""
Written by: Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Claude Opus 5.6, Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-31
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock

from sk8r.core.project import Project
from sk8r.guard.commands import check_command
from sk8r.trucks.opencode import OpenCodeTruck, build_opencode_extension
from sk8r.trucks.opencode.config import PLUGIN_CONTENT, PLUGIN_PATH
from sk8r.trucks.opencode.hook import main as hook_main
from sk8r.trucks.shared.installed_files import HookFile

_NODE = shutil.which("node") or ""
_MODEL_SLUG = "opencode/deepseek-v4.1-flash-free"
_POLICY = f"""schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
lead = "{_MODEL_SLUG}"
agreement = "AGENTS.md"

[teammates.deepseek]
model = "{_MODEL_SLUG}"
"""

_NODE_COMMAND_HARNESS = r"""
import assert from "node:assert/strict"
import { writeFileSync } from "node:fs"
import { join } from "node:path"
import { pathToFileURL } from "node:url"

const [pluginPath, repoDir] = process.argv.slice(2)
const plugin = (await import(pathToFileURL(pluginPath).href)).default

const sessionHooks = new Map()
const toolHooks = new Map()
const shellHooks = new Map()
await plugin.setup({
  location: { directory: repoDir, project: { directory: repoDir } },
  session: { hook: async (name, fn) => { sessionHooks.set(name, fn) } },
  tool: { hook: async (name, fn) => { toolHooks.set(name, fn) } },
  shell: { hook: async (name, fn) => { shellHooks.set(name, fn) } },
})

const onContext = sessionHooks.get("context")
const onAfter = toolHooks.get("execute.after")
const onShell = shellHooks.get("create.before")
assert.ok(onContext && onAfter && onShell)

const model = { providerID: "opencode", id: "deepseek-v4.1-flash-free" }
await onContext({ sessionID: "s1", model, system: [] })
await onShell({ command: "git status", cwd: repoDir, shell: "pwsh.exe" })
await assert.rejects(() => onShell({ command: "Remove-Item -Recurse -Force .git", cwd: repoDir, shell: "pwsh.exe" }), /sk8r:/)
await assert.rejects(() => onShell({ command: "rm -rf .git", cwd: repoDir, shell: "/bin/bash" }), /sk8r:/)
await onShell({ command: 'if ($env:CI -eq "true") { Write-Output "ci" }', cwd: repoDir, shell: "pwsh.exe" })

writeFileSync(join(repoDir, "AGENTS.md"), "# Changed by shell\n", "utf8")
const completedEvent = { sessionID: "s1", tool: "shell", status: "completed", result: { content: "done" } }
await onAfter(completedEvent)
assert.deepEqual(completedEvent.result, { content: "done" })

async function notices(sessionID) {
  const system = []
  await onContext({ sessionID, model, system })
  return system.filter(item => item.text.includes("project rule files changed"))
}
assert.match((await notices("s1"))[0].text, /AGENTS.md.*Tell the user/)
await onAfter(completedEvent)
await sessionHooks.get("experimental.step")({sessionID: "s1", first: false})
assert.equal((await notices("s1")).length, 1)
assert.equal((await notices("s2")).length, 0)
writeFileSync(join(repoDir, "sk8r.toml"), "# Changed again\n", "utf8")
await onAfter(completedEvent)
await sessionHooks.get("compaction")({sessionID: "s1"})
assert.equal((await notices("s1")).length, 2)
await sessionHooks.get("experimental.step")({sessionID: "s1", first: true})
assert.equal((await notices("s1")).length, 0)

const fallbackToolHooks = new Map()
await plugin.setup({
  location: { directory: repoDir, project: { directory: repoDir } },
  session: { hook: async () => {} },
  tool: { hook: async (name, fn) => { fallbackToolHooks.set(name, fn) } },
})
const onBefore = fallbackToolHooks.get("execute.before")
await onBefore({ tool: "shell", input: { command: "git status" } })
await assert.rejects(() => onBefore({ tool: "shell", input: { command: "rm -rf .git" } }), /sk8r:/)
await assert.rejects(() => onBefore({ tool: "my_shell", info: { options: { permission: "shell" } }, input: { command: "rm -rf .git" } }), /sk8r:/)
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


def _ask(payload: dict[str, Any]) -> tuple[int, dict[str, Any], str]:
    out, err = io.StringIO(), io.StringIO()
    code = hook_main(io.BytesIO(json.dumps(payload).encode("utf-8")), out, err, [])
    return code, json.loads(out.getvalue() or "{}"), err.getvalue()


class OpenCodeCommandsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.repo = _repo(self.base / "repo")

    def test_opencode_hook_checks_shell_commands_reported_shell_and_workdir(self) -> None:
        def ask_shell(command: str, *, shell: str = "", cwd: Path | str | None = None, event: str = "shell.create.before", workdir: Any = ..., tool: str = "shell", permission: str | None = None) -> str:
            payload: dict[str, Any] = {
                "event": event, "tool": tool,
                "input": {"command": command, **({} if workdir is ... else {"workdir": workdir})},
                "cwd": str(self.repo if cwd is None else cwd),
                "worktree": str(self.repo), "shell": shell,
                **({} if permission is None else {"permission": permission}),
            }
            code, reply, _ = _ask(payload)
            self.assertEqual(code, 0)
            return str(reply["decision"])

        self.assertEqual(ask_shell("git status", shell="/bin/bash"), "allow")
        self.assertEqual(ask_shell("rm -rf .git", shell="/bin/bash"), "deny")
        self.assertEqual(ask_shell("unlink sk8r.toml", shell="/bin/bash"), "deny")
        self.assertEqual(ask_shell("Remove-Item -Recurse -Force .git", shell=r"C:\Program Files\PowerShell\7\pwsh.exe"), "deny")
        self.assertEqual(ask_shell("d^el sk8r.toml", shell=r"C:\Windows\System32\cmd.exe"), "deny")
        self.assertEqual(ask_shell("del/q sk8r.toml", shell="cmd.exe"), "deny")
        self.assertEqual(ask_shell("@(echo ok & rd /s /q .git)", shell="cmd"), "deny")
        self.assertEqual(ask_shell("del %X%", shell="cmd"), "deny")
        self.assertEqual(ask_shell("del/q build", shell="cmd"), "allow")
        self.assertEqual(ask_shell('if ($env:CI -eq "true") { Write-Output "ci" }', shell=r"C:\Program Files\PowerShell\7\pwsh.exe"), "allow")
        self.assertEqual(ask_shell("rm -rf .git", event="tool.execute.before", tool="my_shell", permission="shell"), "deny")
        self.assertEqual(ask_shell("git status", event="tool.execute.before", tool="my_shell", permission="shell"), "allow")
        other = _repo(self.base / "other")
        self.assertEqual(ask_shell("rm -rf sk8r.toml", event="tool.execute.before", workdir=str(other)), "deny")
        for bad_dir in ("relative/dir", str(self.base / "missing"), ""):
            with self.subTest(bad_dir=bad_dir):
                self.assertEqual(ask_shell("rm -rf build", event="tool.execute.before", workdir=bad_dir), "deny")
                self.assertEqual(ask_shell("echo ok", event="tool.execute.before", workdir=bad_dir), "allow")
        with mock.patch("sk8r.trucks.opencode.truck.sys.platform", "win32"):
            self.assertEqual(ask_shell("Remove-Item .git", event="tool.execute.before"), "deny")
            self.assertEqual(ask_shell("unlink sk8r.toml", event="tool.execute.before"), "deny")

    def test_opencode_rule_watch_and_legacy_plugin_upgrade(self) -> None:
        self.assertEqual(_ask({"event": "session.context", "cwd": str(self.repo), "session_id": "s1"})[1]["context"], "The sk8r guard ran at chat startup.")
        self.assertEqual(_ask({"event": "tool.execute.after", "tool": "shell", "cwd": str(self.repo), "worktree": str(self.repo)}), (0, {}, ""))
        (self.repo / "sk8r.toml").write_text(_POLICY + "\n# changed\n", encoding="utf-8")
        code, reply, _ = _ask({"event": "tool.execute.after", "tool": "shell", "cwd": str(self.repo), "worktree": str(self.repo)})
        self.assertEqual(code, 0)
        self.assertIn("sk8r.toml", reply["context"])

        plugin_from_0_5_0 = "d8e64cc2cfc37b007cb53d4f30beea36c359d4135c3b93b65a60ade5fde6172e"
        plugin_from_0_6_0 = "9510d750bcf21d74a6870443671cd14179e79fd415a4d7a70f709090ac4ae3af"
        plugin, skill = OpenCodeTruck.files
        assert isinstance(plugin, HookFile)
        self.assertIn(plugin_from_0_5_0, plugin.previous_hashes)
        self.assertIn(plugin_from_0_6_0, plugin.previous_hashes)
        self.assertIn("4d5c2414deb74e8b54de91d8d61d505931204cb3f8899d610bec47b255157c1d", plugin.previous_hashes)
        old_plugin = b"export default {}\n"
        known = replace(plugin, previous_hashes=(hashlib.sha256(old_plugin).hexdigest(),))
        self.enterContext(mock.patch.object(OpenCodeTruck, "files", (known, skill)))

        _git(self.repo, "checkout", "--", "sk8r.toml")
        project = Project(self.repo, user_data={})
        self.assertTrue(project.connection.register(build_opencode_extension()))
        (self.repo / PLUGIN_PATH).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / PLUGIN_PATH).write_bytes(old_plugin)
        with mock.patch.object(OpenCodeTruck, "_check_program", return_value=None):
            findings = [f for f in project.doctor.run(quick=False).findings if f.code == "opencode.plugin"]
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].group, "tidy")
        self.assertIn("older version", findings[0].summary)

        upgrade = project.setup.plan_setup(mode="project")
        project.setup.apply_setup(upgrade, confirmed=True)
        _git(self.repo, "add", "sk8r.toml")
        _git(self.repo, "commit", "-q", "--allow-empty", "-m", "upgrade")
        self.assertEqual((self.repo / PLUGIN_PATH).read_bytes(), PLUGIN_CONTENT)
        with mock.patch.object(OpenCodeTruck, "_check_program", return_value=None):
            self.assertEqual([f for f in project.doctor.run(quick=False).findings if f.code == "opencode.plugin"], [])

    @unittest.skipUnless(_NODE, "Node.js is not available on PATH")
    def test_opencode_js_filter_never_skips_anything_check_command_refuses(self) -> None:
        commands = [
            "rm -rf .git", r"r\m -rf .git", "'r'm -rf .git", '"r"m -rf .git', "r`m -rf .git", "r\\\nm -rf .git",
            "r\u2018m\u2019 -rf .git", "unlin\u212a sk8r.toml",
            "Remove-Item -Recurse -Force .git", "Remove-Item FileSystem::sk8r.toml", r"Remove-Item \\?\Volume{1234}\sk8r.toml",
            "Move-Item sk8r.toml x.toml", "Rename-Item AGENTS.md x.md", "mv sk8r.toml x.toml",
            "del /f /q sk8r.toml", "d^el sk8r.toml", "del/q sk8r.toml", "@del sk8r.toml", "(del sk8r.toml)", "del %X%", "rd /s /q .git", "ri .git", "mi sk8r.toml x", "rni AGENTS.md x",
            "unlink sk8r.toml", "shred sk8r.toml", "find . -name sk8r.toml -delete", "find . -exec rm {} +",
            "xargs rm", "eval 'rm -rf .git'", "iex 'Remove-Item .git'", "bash -c 'rm -rf .git'",
            "pwsh -c 'Remove-Item .git'", "cmd /c rd /s /q .git", "env -S 'rm -rf .git'", ". /dev/stdin",
            "gh alias set x -", "rg --pre ./evil.sh foo", "rg --pre=./evil.sh foo", "git rm sk8r.toml", "git mv AGENTS.md old",
            "git worktree remove .", "git.exe worktree remove .", "git submodule foreach 'rm -rf .git'",
            "git rebase -x 'rm -rf .git' main", "git rebase --exec='rm -rf .git' main", "git rebase -x",
            "start /d .. rm -rf .git",
            "python -c 'rm -rf .git'", "echo " + "a " * 600, "git status", "git diff --stat",
            "git worktree list", "git submodule status", "git rebase main", "rg foo src",
            "python -B -m unittest discover -s tests", "uvx ruff check src tests", "uvx pyright src tests",
            "npm test", "Get-ChildItem -Recurse -Name src",
        ]
        runner = (
            'import { readFileSync } from "node:fs"\n'
            + PLUGIN_CONTENT.decode("utf-8").replace("export default", "const _plugin =")
            + "\nconst cmds = JSON.parse(readFileSync(0, 'utf8'));\n"
            + "process.stdout.write(JSON.stringify(cmds.map((c) => needsCommandCheck(c))));\n"
        )
        script = self.base / "filter_check.mjs"
        script.write_text(runner, encoding="utf-8")
        res = subprocess.run([_NODE, str(script)], input=json.dumps(commands), capture_output=True, text=True, check=True)
        checked = json.loads(res.stdout)
        for cmd, sent_to_hook in zip(commands, checked, strict=True):
            bash_ok = check_command(cmd, shell="bash", cwd=self.repo, project_root=self.repo).allowed
            ps_ok = check_command(cmd, shell="powershell", cwd=self.repo, project_root=self.repo).allowed
            cmd_ok = check_command(cmd, shell="cmd", cwd=self.repo, project_root=self.repo).allowed
            if not bash_ok or not ps_ok or not cmd_ok:
                self.assertTrue(sent_to_hook, f"JS filter skipped a refused command: {cmd!r}")
        harmless_commands = ("git status", "git diff --stat", "git worktree list", "git submodule status",
                             "git rebase main", "rg foo src", "uvx ruff check src tests", "npm test")
        for harmless in harmless_commands:
            self.assertFalse(checked[commands.index(harmless)], f"Expected fast skip for {harmless!r}")

    @unittest.skipUnless(_NODE, "Node.js is not available on PATH")
    def test_opencode_js_shell_and_after_hooks_under_node(self) -> None:
        plugin_file = self.base / "sk8r-test.mjs"
        src_dir = str(Path(__file__).resolve().parents[1] / "src")
        env = os.environ.copy()
        env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else src_dir
        patched = PLUGIN_CONTENT.decode("utf-8").replace(
            "execFile(\n      findHook([payload.cwd, payload.worktree]),\n      [],",
            'execFile(\n      process.env.SK8R_TEST_PYTHON,\n      ["-m", "sk8r.trucks.opencode.hook"],',
            1,
        )
        plugin_file.write_text(patched, encoding="utf-8")
        env["SK8R_TEST_PYTHON"] = sys.executable
        harness = self.base / "cmd_harness.mjs"
        harness.write_text(_NODE_COMMAND_HARNESS, encoding="utf-8")
        run = subprocess.run([_NODE, str(harness), str(plugin_file), str(self.repo)], check=False, env=env, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr or run.stdout)

        bad_env = {**os.environ, "PATH": str(self.base / "empty-bin")}
        real_plugin = self.repo / PLUGIN_PATH
        real_plugin.parent.mkdir(parents=True, exist_ok=True)
        real_plugin.write_bytes(PLUGIN_CONTENT)
        missing = subprocess.run(
            [
                _NODE, "--input-type=module", "-e",
                (
                    "import { pathToFileURL } from 'node:url';"
                    "const p = (await import(pathToFileURL(process.argv[1]).href)).default;"
                    "let onShell;"
                    "await p.setup({ location: { directory: process.argv[2] }, session: { hook: async () => {} }, "
                    "tool: { hook: async () => {} }, shell: { hook: async (_n, fn) => { onShell = fn } } });"
                    "await onShell({ command: 'git status', cwd: process.argv[2], shell: 'pwsh' });"
                    "try { await onShell({ command: 'rm -rf .git', cwd: process.argv[2], shell: 'bash' }); process.exit(1) }"
                    "catch (e) { if (!String(e.message).includes('could not run')) process.exit(2) }"
                ),
                str(real_plugin), str(self.repo),
            ],
            check=False, env=bad_env, capture_output=True, text=True,
        )
        self.assertEqual(missing.returncode, 0, missing.stderr or missing.stdout)


if __name__ == "__main__":
    unittest.main()
