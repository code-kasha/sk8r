"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-31
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

import json

_PLUGIN_TEMPLATE = """import { execFile } from "node:child_process"
import { accessSync, constants, existsSync, lstatSync, readlinkSync, realpathSync, statSync } from "node:fs"
import { homedir } from "node:os"
import { delimiter, dirname, isAbsolute, join, parse, relative, resolve, sep } from "node:path"

const HOOK = __HOOK__
const TIMEOUT = __TIMEOUT__
const WRITE_TOOLS = new Set(__WRITE_TOOLS__)
const SHELL_TOOLS = new Set(__SHELL_TOOLS__)
const INPUT_KEYS = ["path", "filePath", "file_path", "patchText", "patch", "command", "input", "workdir"]
const PATH_KEYS = ["path", "filePath", "file_path"]
const TRIGGER_RE = /(?:^|[^a-z0-9_-])(rm|rmdir|unlink|shred|mv|remove-item|move-item|rename-item|ri|mi|rni|del|erase|rd|move|ren|rename|eval|trap|iex|invoke-expression|bash|sh|dash|zsh|pwsh|powershell|cmd|find|xargs|source|env)(?:$|[^a-z0-9_-])/i
const EXTRA_TRIGGER_RE = /(?:^|[^a-z0-9_-])(?:rg(?:\\.exe)?\\b[\\s\\S]*--pre(?:=|\\s|$)|gh(?:\\.exe)?\\b[\\s\\S]*\\balias\\b|git(?:\\.exe)?\\b[\\s\\S]*(?:\\bworktree\\b[\\s\\S]*\\bremove\\b|\\bsubmodule\\b[\\s\\S]*\\bforeach\\b|\\brebase\\b[\\s\\S]*(?:^|\\s)(?:-[a-z]*x|--ex)))/i
const UNSAFE_SYNTAX_RE = /[^\\x20-\\x7e\\t\\r\\n]|[$`(){}<>@^%]/
const DOT_CMD_RE = /(?:^|[\\s;&|])\\.(?:\\s|$)/

function needsCommandCheck(command) {
  if (typeof command !== "string") return true
  if (!command.trim()) return false
  if (command.length > 512) return true
  if (UNSAFE_SYNTAX_RE.test(command) || DOT_CMD_RE.test(command) || TRIGGER_RE.test(command) || EXTRA_TRIGGER_RE.test(command)) return true
  const folded = command.replace(/\\\\\\r?\\n/g, "").replace(/["'\\\\`]/g, "")
  return TRIGGER_RE.test(folded) || EXTRA_TRIGGER_RE.test(folded) || DOT_CMD_RE.test(folded)
}

function slimInput(input) {
  if (!input || typeof input !== "object" || Array.isArray(input)) return input ?? {}
  const out = {}
  for (const key of INPUT_KEYS) if (key in input) out[key] = input[key]
  if ("edits" in input) {
    out.edits = Array.isArray(input.edits)
      ? input.edits.map((item) => {
          if (!item || typeof item !== "object" || Array.isArray(item)) return item
          const slim = {}
          for (const key of PATH_KEYS) if (key in item) slim[key] = item[key]
          return slim
        })
      : input.edits
  }
  return out
}

function contains(folder, path) {
  const rest = relative(folder, path)
  return rest === "" || (!isAbsolute(rest) && rest !== ".." && !rest.startsWith(".." + sep))
}

function finalPath(path) {
  try { return realpathSync.native(path) } catch { return resolve(path) }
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
      try { target = readlinkSync(step) } catch { continue }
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
  try { lstatSync(path); return true } catch { return false }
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

class HookMissing extends Error {}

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
    } catch { continue }
    if (!isSupplied(program, starts, roots)) return program
  }
  throw new HookMissing()
}

function callHook(payload) {
  return new Promise((resolve, reject) => {
    const child = execFile(
      findHook([payload.cwd, payload.worktree]),
      [],
      { encoding: "utf8", timeout: TIMEOUT, maxBuffer: 1024 * 1024, windowsHide: true },
      (error, stdout) => {
        if (error) return reject(error)
        try { resolve(JSON.parse(stdout)) } catch { resolve(null) }
      },
    )
    child.stdin.on("error", () => {})
    child.stdin.end(JSON.stringify(payload))
  })
}

function cleanReason(raw) {
  if (typeof raw !== "string") return ""
  const text = raw
    .replace(/(?:\\x1b\\[|\\x9b)[\\x30-\\x3f]*[\\x20-\\x2f]*[@-~]|(?:\\x1b\\]|\\x9d)(?:[^\\x07\\x1b\\x9c]|\\x1b(?!\\\\))*(?:\\x07|\\x1b\\\\|\\x9c|$)|(?:\\x1b[PX^_]|[\\x90\\x98\\x9e\\x9f])(?:[^\\x1b\\x9c]|\\x1b(?!\\\\))*(?:\\x1b\\\\|\\x9c|$)/g, "")
    .replace(/[\\u061c\\u200b-\\u200f\\u202a-\\u202e\\u2060-\\u2069\\ufeff]/g, "")
    .replace(/\\r\\n|[\\r\\n\\t\\u2028\\u2029]/g, " ")
    .replace(/[\\x00-\\x1f\\x7f-\\x9f]/g, "").trim()
  return Array.from(text.slice(0, 1200)).slice(0, 600).join("")
}

async function checkBefore(payload, kind) {
  let result
  try {
    result = await callHook(payload)
  } catch (error) {
    const hint = error instanceof HookMissing ? HOOK + " isn't on PATH outside this project. " : ""
    throw new Error("sk8r: [guard.unavailable] The " + kind + " check could not run, so this " + kind + " is blocked. " + hint + "Run sk8r --ext opencode doctor. Agent: stop, report this, and don't work around it.")
  }
  if (result?.decision === "deny") {
    const reason = cleanReason(result.reason)
    throw new Error(reason || "sk8r: [guard.denied] The " + kind + " was denied. Ask the owner to review it. Agent: stop, report this, and don't work around it.")
  }
  if (result?.decision !== "allow") {
    throw new Error("sk8r: [guard.invalid_reply] Invalid hook response, so this " + kind + " is blocked. Check plugin and hook versions. Agent: stop, report this, and don't work around it.")
  }
}

export default {
  id: "sk8r",
  async setup(ctx) {
    const models = new Map()
    const summaries = new Map()
    const pendingWatches = new Map()
    const pendingNotes = new Map()
    const hasShellHook = typeof ctx.shell?.hook === "function"
    await ctx.session.hook("experimental.step", (event) => {
      if (event?.first && event.sessionID) pendingNotes.delete(event.sessionID)
    })
    await ctx.session.hook("context", async (event) => {
      if (event?.sessionID && event?.model) models.set(event.sessionID, event.model)
      if (!Array.isArray(event?.system)) return
      const key = event?.sessionID || ""
      let text = summaries.get(key)
      if (text === undefined) {
        try {
          const result = await callHook({ event: "session.context", cwd: ctx.location?.directory ?? "", session_id: key })
          text = typeof result?.context === "string" ? result.context : ""
          summaries.set(key, text)
        } catch {
          text = ""
        }
      }
      if (text) event.system.push({ type: "text", text })
      const watch = pendingWatches.get(key)
      if (watch) {
        await watch
        if (pendingWatches.get(key) === watch) pendingWatches.delete(key)
      }
      for (const text of pendingNotes.get(key) ?? []) event.system.push({ type: "text", text })
    })
    await ctx.session.hook("compaction", async (event) => {
      await pendingWatches.get(event?.sessionID)
      if (event?.sessionID) summaries.delete(event.sessionID)
    })
    if (hasShellHook) {
      await ctx.shell.hook("create.before", async (event) => {
        const command = event?.command
        if (!needsCommandCheck(command)) return
        await checkBefore(
          {
            event: "shell.create.before",
            tool: "shell",
            input: { command },
            cwd: event?.cwd ?? "",
            shell: event?.shell ?? "",
            worktree: ctx.location?.project?.directory ?? null,
          },
          "command",
        )
      })
    }
    await ctx.tool.hook("execute.before", async (event) => {
      const toolName = typeof event?.tool === "string" ? event.tool.toLowerCase() : ""
      const permission = event?.info?.options?.permission ?? null
      if (WRITE_TOOLS.has(toolName) || permission === "edit") {
        await checkBefore(
          {
            event: "tool.execute.before",
            tool: toolName,
            input: slimInput(event?.input),
            permission,
            cwd: ctx.location?.directory ?? "",
            worktree: ctx.location?.project?.directory ?? null,
            model: models.get(event?.sessionID) ?? null,
          },
          "write",
        )
        return
      }
      if (!hasShellHook && (SHELL_TOOLS.has(toolName) || permission === "shell")) {
        const command = event?.input?.command
        if (!needsCommandCheck(command)) return
        await checkBefore(
          {
            event: "tool.execute.before",
            tool: toolName || "shell",
            input: slimInput(event?.input),
            permission,
            cwd: ctx.location?.directory ?? "",
            worktree: ctx.location?.project?.directory ?? null,
          },
          "command",
        )
      }
    })
    await ctx.tool.hook("execute.after", async (event) => {
      const toolName = typeof event?.tool === "string" ? event.tool.toLowerCase() : ""
      const permission = event?.info?.options?.permission ?? null
      if (!SHELL_TOOLS.has(toolName) && permission !== "shell") return
      const key = event?.sessionID
      if (!key) return
      const notes = pendingNotes.get(key) ?? new Set()
      pendingNotes.set(key, notes)
      const prev = pendingWatches.get(key) ?? Promise.resolve()
      const next = prev.then(async () => {
        try {
          const result = await callHook({ event: "tool.execute.after", tool: toolName || "shell", cwd: ctx.location?.directory ?? "", worktree: ctx.location?.project?.directory ?? null })
          if (typeof result?.context === "string" && result.context) notes.add(result.context)
        } catch {}
      })
      pendingWatches.set(key, next)
    })
  },
}
"""


def render_plugin(hook_command: str, timeout_ms: int, write_tools: tuple[str, ...], shell_tools: tuple[str, ...]) -> bytes:
    return (
        _PLUGIN_TEMPLATE.replace("__HOOK__", json.dumps(hook_command))
        .replace("__TIMEOUT__", str(timeout_ms))
        .replace("__WRITE_TOOLS__", json.dumps(list(write_tools)))
        .replace("__SHELL_TOOLS__", json.dumps(list(shell_tools)))
        .encode("utf-8")
    )
