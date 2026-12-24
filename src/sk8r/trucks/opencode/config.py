"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon
Reviewed by:
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

PLUGIN_DIR = ".opencode/plugins"
PLUGIN_PATH = f"{PLUGIN_DIR}/sk8r.js"
SKILL_DIR = ".opencode/skills/sk8r"
SKILL_PATH = f"{SKILL_DIR}/SKILL.md"
HOOK_COMMAND = "sk8r-opencode-hook"
HOOK_TIMEOUT_MS = 15000
WRITE_TOOLS = ("write", "edit", "patch", "apply_patch", "multiedit")
PROTECTED_FILES = (
    PLUGIN_PATH,
    SKILL_PATH,
    "opencode.json",
    "opencode.jsonc",
    ".opencode/opencode.json",
    ".opencode/opencode.jsonc",
)

PLUGIN_CONTENT = b"""import { execFileSync } from "node:child_process"

const HOOK = "sk8r-opencode-hook"
const TIMEOUT = 15000
const WRITE_TOOLS = new Set(["write", "edit", "patch", "apply_patch", "multiedit"])

function callHook(payload) {
  const output = execFileSync(HOOK, [], {
    input: JSON.stringify(payload),
    encoding: "utf8",
    timeout: TIMEOUT,
    maxBuffer: 1024 * 1024,
    windowsHide: true,
  })
  return JSON.parse(output)
}

export default {
  id: "sk8r",
  async setup(ctx) {
    const models = new Map()
    const summaries = new Map()
    await ctx.session.hook("context", async (event) => {
      if (event?.sessionID && event?.model) {
        models.set(event.sessionID, event.model)
      }
      if (!Array.isArray(event?.system)) return
      const key = event?.sessionID || ""
      let text = summaries.get(key)
      if (text === undefined) {
        try {
          const result = callHook({
            event: "session.context",
            cwd: ctx.location?.directory ?? "",
            session_id: key,
          })
          text = typeof result?.context === "string" ? result.context : ""
        } catch {
          text = ""
        }
        summaries.set(key, text)
      }
      if (text) {
        event.system.push({ type: "text", text })
      }
    })
    await ctx.session.hook("compaction", async (event) => {
      if (event?.sessionID) {
        summaries.delete(event.sessionID)
      }
    })
    await ctx.tool.hook("execute.before", async (event) => {
      const permission = event?.info?.options?.permission ?? null
      if (!WRITE_TOOLS.has(event?.tool) && permission !== "edit") return
      const payload = {
        event: "tool.execute.before",
        tool: event?.tool ?? "",
        input: event?.input ?? {},
        permission,
        cwd: ctx.location?.directory ?? "",
        worktree: ctx.location?.project?.directory ?? null,
        model: models.get(event?.sessionID) ?? null,
      }
      let result
      try {
        result = callHook(payload)
      } catch (error) {
        throw new Error("sk8r: the write check could not run, so this write is blocked (" + (error?.message ?? "unknown error") + ")")
      }
      if (!result || typeof result !== "object") {
        throw new Error("sk8r: invalid hook response, so this write is blocked.")
      }
      if (result.decision === "deny") {
        throw new Error(typeof result.reason === "string" && result.reason ? result.reason : "sk8r: write denied.")
      }
      if (result.decision !== "allow") {
        throw new Error("sk8r: missing hook decision, so this write is blocked.")
      }
    })
  },
}
"""

SKILL_CONTENT = b"""---
name: sk8r
description: Use when picking up, recording or handing off work in a project configured with sk8r, or when a file edit was denied by the sk8r guard.
---

# sk8r workflow

- Start with `sk8r status` and `sk8r handoff list`. Read the relevant handoff with
  `sk8r handoff read <id>` and confirm its next action against the workspace.
- If the guard denies an edit, stop. Send a read-only proposal to the project lead
  named in the message. Do not make the same change through a shell command.
- Record the decision and next action with
  `sk8r handoff write --from <actor> --summary "<summary>" --next "<step>"`.
- Use `sk8r --ext opencode doctor` to check setup, and `sk8r undo preview` for
  writes recorded by sk8r.
"""


def is_current_asset(data: bytes | None, expected: bytes) -> bool:
    if data is None:
        return False
    return data.replace(b"\r\n", b"\n") == expected.replace(b"\r\n", b"\n")
