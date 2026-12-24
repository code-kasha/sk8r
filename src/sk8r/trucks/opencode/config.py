"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (Medium), GPT-6.3 Astra, Claude Opus 5.6
Date: 2026-12-24
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

import json

PLUGIN_DIR = ".opencode/plugins"
ALT_PLUGIN_DIR = ".opencode/plugin"
PLUGIN_PATH = f"{PLUGIN_DIR}/sk8r.js"
SKILL_DIR = ".opencode/skills/sk8r"
SKILL_PATH = f"{SKILL_DIR}/SKILL.md"
HOOK_COMMAND = "sk8r-opencode-hook"
HOOK_TIMEOUT_MS = 15000
WRITE_TOOLS = ("write", "edit", "patch", "apply_patch", "multiedit")
CONFIG_FILES = (
    "opencode.json",
    "opencode.jsonc",
    ".opencode/opencode.json",
    ".opencode/opencode.jsonc",
)
PROTECTED_FILES = (
    PLUGIN_PATH,
    SKILL_PATH,
    *CONFIG_FILES,
)

_PLUGIN_TEMPLATE = """import { execFile } from "node:child_process"
import { accessSync, constants, existsSync, lstatSync, readlinkSync, realpathSync, statSync } from "node:fs"
import { homedir } from "node:os"
import { delimiter, dirname, isAbsolute, join, parse, relative, resolve, sep } from "node:path"

const HOOK = __HOOK__
const TIMEOUT = __TIMEOUT__
const WRITE_TOOLS = new Set(__WRITE_TOOLS__)
const INPUT_KEYS = ["path", "filePath", "file_path", "patchText", "patch", "command", "input"]
const PATH_KEYS = ["path", "filePath", "file_path"]

function slimInput(input) {
  if (!input || typeof input !== "object" || Array.isArray(input)) return input ?? {}
  const out = {}
  for (const key of INPUT_KEYS) {
    if (key in input) out[key] = input[key]
  }
  if ("edits" in input) {
    if (Array.isArray(input.edits)) {
      out.edits = input.edits.map((item) => {
        if (!item || typeof item !== "object" || Array.isArray(item)) return item
        const slim = {}
        for (const key of PATH_KEYS) {
          if (key in item) slim[key] = item[key]
        }
        return slim
      })
    } else {
      out.edits = input.edits
    }
  }
  return out
}

function contains(folder, path) {
  const rest = relative(folder, path)
  return rest === "" || (!isAbsolute(rest) && rest !== ".." && !rest.startsWith(".." + sep))
}

function finalPath(path) {
  try {
    return realpathSync.native(path)
  } catch {
    return resolve(path)
  }
}

function parents(path) {
  const found = [path]
  while (dirname(path) !== path) found.push((path = dirname(path)))
  return found
}

function route(path) {
  const steps = []
  const links = []
  const seen = new Set([path])
  for (const current of seen) {
    if (seen.size > 40) throw new Error("too many links: " + path)
    for (const step of parents(current)) {
      steps.push(step)
      let target
      try {
        target = readlinkSync(step)
      } catch {
        continue
      }
      links.push(step)
      seen.add(resolve(dirname(step), target, relative(step, current)))
    }
  }
  return { steps, links }
}

function isSame(one, other) {
  const [first, second] = [one, other].map((path) => statSync(path, { bigint: true }))
  return first.dev === second.dev && first.ino === second.ino
}

function isPresent(path) {
  try {
    lstatSync(path)
    return true
  } catch {
    return false
  }
}

function projectFolder(start, home) {
  const folders = parents(start).filter((folder) => dirname(folder) !== folder && !contains(folder, home))
  for (const name of [".git", "sk8r.toml"]) {
    const found = folders.filter((folder) => isPresent(join(folder, name))).at(-1)
    if (found) return found
  }
  return folders.includes(start) ? start : null
}

function isSupplied(program, starts, roots) {
  try {
    const final = realpathSync.native(program)
    const { steps, links } = route(program)
    const placed = [program, final, ...links].map((place) => dirname(place))
    if (placed.some((folder) => starts.some((start) => isSame(folder, start)))) return true
    return [...new Set([...steps, ...parents(final)])].some((step) => roots.some((root) => isSame(step, root)))
  } catch {
    return true
  }
}

function findHook(folders) {
  const home = finalPath(homedir())
  const starts = [process.cwd(), ...folders]
    .filter((folder) => typeof folder === "string" && isAbsolute(folder) && existsSync(folder))
    .map(finalPath)
  const roots = starts.map((start) => projectFolder(start, home)).filter(Boolean)
  for (const raw of (process.env.PATH ?? "").split(delimiter)) {
    const entry = raw.trim().replace(/^"|"$/g, "")
    if (!isAbsolute(entry) || (process.platform === "win32" && parse(entry).root.length < 3)) continue
    const program = join(entry, process.platform === "win32" ? HOOK + ".exe" : HOOK)
    try {
      if (!statSync(program).isFile()) continue
      if (process.platform !== "win32") accessSync(program, constants.X_OK)
    } catch {
      continue
    }
    if (!isSupplied(program, starts, roots)) return program
  }
  throw new Error(HOOK + " isn't on PATH outside this project")
}

function callHook(payload) {
  return new Promise((resolve, reject) => {
    const child = execFile(
      findHook([payload.cwd, payload.worktree]),
      [],
      { encoding: "utf8", timeout: TIMEOUT, maxBuffer: 1024 * 1024, windowsHide: true },
      (error, stdout) => {
        if (error) return reject(error)
        try {
          resolve(JSON.parse(stdout))
        } catch (parseError) {
          reject(parseError)
        }
      },
    )
    child.stdin.on("error", () => {})
    child.stdin.end(JSON.stringify(payload))
  })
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
          const result = await callHook({
            event: "session.context",
            cwd: ctx.location?.directory ?? "",
            session_id: key,
          })
          text = typeof result?.context === "string" ? result.context : ""
          summaries.set(key, text)
        } catch {
          text = ""
        }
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
      const toolName = typeof event?.tool === "string" ? event.tool.toLowerCase() : ""
      const permission = event?.info?.options?.permission ?? null
      if (!WRITE_TOOLS.has(toolName) && permission !== "edit") return
      const payload = {
        event: "tool.execute.before",
        tool: toolName,
        input: slimInput(event?.input),
        permission,
        cwd: ctx.location?.directory ?? "",
        worktree: ctx.location?.project?.directory ?? null,
        model: models.get(event?.sessionID) ?? null,
      }
      let result
      try {
        result = await callHook(payload)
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

PLUGIN_CONTENT = (
    _PLUGIN_TEMPLATE.replace("__HOOK__", json.dumps(HOOK_COMMAND))
    .replace("__TIMEOUT__", str(HOOK_TIMEOUT_MS))
    .replace("__WRITE_TOOLS__", json.dumps(list(WRITE_TOOLS)))
    .encode("utf-8")
)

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
