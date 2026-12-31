"""
Written by: GPT-6.3 Astra, Gemini 4 Neon
Reviewed by: Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from sk8r.trucks.opencode.config import PLUGIN_CONTENT
from sk8r.trucks.opencode.truck import OpenCodeTruck
from sk8r.trucks.shared.explanations import Refusal


class OpenCodeRefusalTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node required")
    def test_opencode_distinguishes_process_errors_and_bad_replies(self) -> None:
        astral_py = OpenCodeTruck().clean_reason(
            Refusal("\U0001f600" * 700, "Review it.", target="docs/\U00020000.txt").text("Write", 594)
        )
        source = (
            PLUGIN_CONTENT.decode()
            .replace(
                'import { execFile } from "node:child_process"',
                """import assert from "node:assert/strict"
let output, failure
function execFile(path, args, options, callback) {
  callback(failure, output)
  return { stdin: { on() {}, end() {} } }
}""",
            )
            .replace("findHook([payload.cwd, payload.worktree])", '"hook"')
        )
        cases = f"""
const run = () => checkBefore({{}}, "write")
for (output of ["", "PRIVATE", "null", "[]", "{{}}", '{{"decision":"ask"}}']) {{
  await assert.rejects(run, e => e.message.includes("[guard.invalid_reply]") && e.message.endsWith("Agent: stop, report this, and don't work around it.") && !e.message.includes("PRIVATE"))
}}
for (const reason of ["legacy reason", "sk8r: [guard.never_create] Write blocked."]) {{
  output = JSON.stringify({{decision: "deny", reason}})
  await assert.rejects(run, e => e.message === reason)
}}
for (const reason of ["", "   \\t\\n ", "\\x1b[31m\\x1b[0m", "\\u200b", "\\x00", "\\x9d52;c;SYNTH_SECRET\\x9c", "\\x90SYNTH_SECRET\\x9c", "\\x98A\\x07SYNTH_SECRET\\x9c", "\\x1bXA\\x07SYNTH_SECRET\\x1b\\\\", "\\x98A\\x1b[31mSYNTH_SECRET\\x9c", "\\x1b]0;A\\x1b[31mSYNTH_SECRET\\x07", "\\x1b[38:2:1:2:3m", "\\u061c"]) {{
  output = JSON.stringify({{decision: "deny", reason}})
  await assert.rejects(run, e => e.message.includes("[guard.denied]") && e.message.includes("don't work around it.") && !e.message.includes("SYNTH_SECRET"))
}}
output = JSON.stringify({{decision: "deny", reason: "legacy \\x1b[31mred\\x1b[0m \\u202eoverride\\nline2"}})
await assert.rejects(run, e => e.message === "legacy red override line2")
output = JSON.stringify({{decision: "deny", reason: "L".repeat(2000)}})
await assert.rejects(run, e => e.message.length === 600)
const astral = {json.dumps(astral_py)}
output = JSON.stringify({{decision: "deny", reason: astral}})
await assert.rejects(run, e => e.message === astral && e.message.endsWith("don't work around it.") && e.message.isWellFormed())
output = JSON.stringify({{decision: "deny", reason: "sk8r: a" + "\\u{{20000}}".repeat(700)}})
await assert.rejects(run, e => Array.from(e.message).length === 600 && e.message.isWellFormed())
output = '{{"decision":"deny"}}'
await assert.rejects(run, /guard\\.denied/)
output = '{{"decision":"allow"}}'
await run()
for (const code of [2, "ETIMEDOUT"]) {{
  failure = Object.assign(new Error("PRIVATE"), {{code}})
  await assert.rejects(run, e => e.message.includes("[guard.unavailable]") && e.message.endsWith("Agent: stop, report this, and don't work around it.") && !e.message.includes("PRIVATE"))
}}
"""
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "plugin.mjs"
            script.write_text(source + cases, encoding="utf-8")
            result = subprocess.run(["node", str(script)], check=False, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
