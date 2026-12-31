"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (Medium), GPT-6.3 Astra, Claude Opus 5.6, Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-28
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sk8r.core.project import Project
from sk8r.trucks.opencode import build_opencode_extension
from sk8r.trucks.opencode.config import (
    HOOK_COMMAND,
    PLUGIN_CONTENT,
    PLUGIN_PATH,
    SKILL_PATH,
)
from sk8r.trucks.opencode.hook import main as hook_main

_MODEL_SLUG = "opencode/deepseek-v4.1-flash-free"
_POLICY = f"""schema_version = 1

[project]
name = "demo"
kind = "code"

[agents]
lead = "{_MODEL_SLUG}"
agreement = "AGENTS.md"
never_create = [".env"]

[teammates.deepseek]
model = "{_MODEL_SLUG}"
"""

_NODE_HARNESS = r"""
import assert from "node:assert/strict"
import { writeFileSync } from "node:fs"
import { join } from "node:path"
import { pathToFileURL } from "node:url"

const [pluginPath, repoDir] = process.argv.slice(2)
const mod = await import(pathToFileURL(pluginPath).href)
const plugin = mod.default
assert.equal(plugin.id, "sk8r")

const sessionHooks = new Map()
const toolHooks = new Map()
await plugin.setup({
  location: { directory: repoDir, project: { directory: repoDir } },
  session: { hook: async (name, fn) => { sessionHooks.set(name, fn) } },
  tool: { hook: async (name, fn) => { toolHooks.set(name, fn) } },
})

const onContext = sessionHooks.get("context")
const onCompact = sessionHooks.get("compaction")
const onBefore = toolHooks.get("execute.before")
assert.ok(onContext && onCompact && onBefore)

const system1 = []
await onContext({
  sessionID: "s1",
  model: { providerID: "opencode", id: "deepseek-v4.1-flash-free" },
  system: system1,
})
assert.equal(system1.length, 1)
assert.match(system1[0].text, /Ship OpenCode truck/)

const large = "x".repeat(1200000)
const result = await onBefore({
  sessionID: "s1",
  tool: "write",
  info: { options: { permission: "edit" } },
  input: { path: "src/ok.py", content: large },
})
assert.equal(result, undefined)

await assert.rejects(
  () => onBefore({
    sessionID: "s1",
    tool: "write",
    info: { options: { permission: "edit" } },
    input: { path: ".env", content: "SECRET=1" },
  }),
  /sk8r: \[guard\.never_create\]/,
)

writeFileSync(join(repoDir, "TODO.md"), "# Plan\n\n## Pulse\n- In progress: After compaction\n", "utf8")
await onCompact({ sessionID: "s1" })
const system2 = []
await onContext({
  sessionID: "s1",
  model: { providerID: "opencode", id: "deepseek-v4.1-flash-free" },
  system: system2,
})
assert.equal(system2.length, 1)
assert.match(system2[0].text, /After compaction/)
"""


def _git(cwd: Path, *args: str) -> None:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True)


def _policy_repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init")
    (root / "sk8r.toml").write_text(_POLICY, encoding="utf-8")
    (root / "AGENTS.md").write_text("# Agreement\n", encoding="utf-8")
    _git(root, "add", "sk8r.toml", "AGENTS.md")
    _git(root, "commit", "-m", "policy")
    return root


def _write_hook_shim(bin_dir: Path) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    python = sys.executable
    if os.name == "nt":
        shim = bin_dir / f"{HOOK_COMMAND}.cmd"
        shim.write_text(f'@echo off\r\n"{python}" -m sk8r.trucks.opencode.hook %*\r\n', encoding="utf-8")
    else:
        shim = bin_dir / HOOK_COMMAND
        shim.write_text(f'#!/bin/sh\nexec "{python}" -m sk8r.trucks.opencode.hook "$@"\n', encoding="utf-8")
        shim.chmod(0o755)


class OpenCodeSetupTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()

    def test_opencode_setup_and_doctor_verify_plugin_and_policy(self) -> None:
        root = _policy_repo(self.base / "repo")
        (root / "opencode.json").write_text('{"model": "opencode/deepseek-v4.1-flash-free"}\n', encoding="utf-8")
        original_config = (root / "opencode.json").read_bytes()
        project = Project(root)
        self.assertTrue(project.connection.register(build_opencode_extension()))
        self.assertEqual([a for a in project.setup.plan_setup(mode="local").actions if a.owner == "opencode"], [])

        plan = project.setup.plan_setup(mode="project")
        project.setup.apply_setup(plan, confirmed=True)
        self.assertEqual((root / "opencode.json").read_bytes(), original_config)
        for name in (PLUGIN_PATH, SKILL_PATH):
            (root / name).write_bytes((root / name).read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual([a for a in project.setup.plan_setup(mode="project").actions if a.owner == "opencode"], [])
        _git(root, "add", "sk8r.toml")
        _git(root, "commit", "--allow-empty", "-m", "setup")

        def doctor(executable: str | None = "git") -> list[tuple[str, str]]:
            with mock.patch("sk8r.trucks.shared.project_files.find_program", return_value=executable):
                findings = project.doctor.run(quick=False).findings
            return [(f.group, f.summary) for f in findings if f.code == "opencode.plugin"]

        with mock.patch("sk8r.trucks.opencode.OpenCodeTruck._check_program", return_value=None):
            self.assertEqual(doctor(), [])
            (root / "opencode.jsonc").write_text('// comment\n{"plugins": ["-sk8r",],}\n', encoding="utf-8")
            self.assertEqual(doctor()[0][0], "broken")
            (root / "opencode.jsonc").write_text("{not valid json", encoding="utf-8")
            self.assertEqual(doctor()[0][0], "broken")
            (root / "opencode.jsonc").unlink()
            shadow = root / ".opencode" / "plugin" / "a.js"
            shadow.parent.mkdir(parents=True, exist_ok=True)
            shadow.write_text('export default { id: "sk8r", setup() {} }\n', encoding="utf-8")
            self.assertEqual(doctor()[0][0], "broken")
            shadow.unlink()
        self.assertIn("not on PATH", doctor(None)[0][1])
        self.assertIn("exit code", doctor("git")[0][1])

        installed = (root / PLUGIN_PATH).read_bytes()
        (root / PLUGIN_PATH).write_text("export default { id: 'sk8r', setup() {} }\n", encoding="utf-8")
        self.assertEqual(doctor()[0][0], "broken")
        (root / PLUGIN_PATH).write_bytes(installed)
        (root / SKILL_PATH).unlink()
        with mock.patch("sk8r.trucks.opencode.OpenCodeTruck._check_program", return_value=None):
            self.assertEqual(doctor()[0][0], "tidy")
        (root / PLUGIN_PATH).unlink()
        self.assertEqual(doctor()[0][0], "tidy")

        out = io.StringIO()
        self.assertEqual(hook_main(stdin=io.BytesIO(b""), stdout=out, stderr=io.StringIO(), argv=["--check"]), 0)
        self.assertEqual(out.getvalue(), "ok\n")
        info = project.connection.run_command("opencode-info", ())
        self.assertEqual(info["hook_command"], HOOK_COMMAND)

    @unittest.skipUnless(shutil.which("node"), "Node.js is not available on PATH")
    def test_opencode_js_plugin_contract_under_node(self) -> None:
        root = _policy_repo(self.base / "repo")
        (root / "TODO.md").write_text(
            "# Plan\n\n## Pulse\n- In progress: Ship OpenCode truck\n",
            encoding="utf-8",
        )
        plugin_file = root / PLUGIN_PATH
        plugin_file.parent.mkdir(parents=True, exist_ok=True)
        plugin_file.write_bytes(PLUGIN_CONTENT)
        test_plugin = plugin_file
        bin_dir = self.base / "bin"
        src_dir = str(Path(__file__).resolve().parents[1] / "src")
        env = os.environ.copy()
        env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else src_dir
        if os.name == "nt":
            test_plugin = self.base / "sk8r-test.mjs"
            patched = PLUGIN_CONTENT.decode("utf-8").replace(
                "execFile(\n      findHook([payload.cwd, payload.worktree]),\n      [],",
                'execFile(\n      process.env.SK8R_TEST_PYTHON,\n      ["-m", "sk8r.trucks.opencode.hook"],',
                1,
            )
            self.assertIn("SK8R_TEST_PYTHON", patched)
            test_plugin.write_text(patched, encoding="utf-8")
            env["SK8R_TEST_PYTHON"] = sys.executable
        else:
            _write_hook_shim(bin_dir)
            env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"

        harness = self.base / "harness.mjs"
        harness.write_text(_NODE_HARNESS, encoding="utf-8")
        run = subprocess.run(
            ["node", str(harness), str(test_plugin), str(root)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(run.returncode, 0, run.stderr or run.stdout)

        bad_env = os.environ.copy()
        bad_env["PATH"] = str(self.base / "empty-bin")
        node_bin = shutil.which("node")
        assert node_bin is not None
        missing_run = subprocess.run(
            [
                node_bin,
                "--input-type=module",
                "-e",
                (
                    "import { pathToFileURL } from 'node:url';"
                    "const p = (await import(pathToFileURL(process.argv[1]).href)).default;"
                    "let before;"
                    "await p.setup({"
                    "  location: { directory: process.argv[2] },"
                    "  session: { hook: async () => {} },"
                    "  tool: { hook: async (n, fn) => { if (n === 'execute.before') before = fn } },"
                    "});"
                    "try { await before({ tool: 'write', input: { path: 'a.py' } }); process.exit(1) }"
                    "catch (e) { if (!String(e.message).includes('[guard.unavailable]')) process.exit(2) }"
                ),
                str(plugin_file),
                str(root),
            ],
            env=bad_env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(missing_run.returncode, 0, missing_run.stderr or missing_run.stdout)


if __name__ == "__main__":
    unittest.main()
