# Try sk8r with your system and AI tool

sk8r is cross-platform: it's plain Python with no other packages, made to run wherever Python 3.12 or newer and Git run.
Nobody can try every system and AI tool alone, though. If yours is marked **open** below, one afternoon of your normal
work answers a question for everyone. You don't need to write code.

Give this page to your AI agent: "Read this and help me with one of the open items."

## Systems

| System | Status |
| --- | --- |
| Windows | Used daily, and in the automatic tests |
| Linux | In the automatic tests (Ubuntu) |
| macOS | In the automatic tests. **Open:** no result yet from someone's own Mac |
| Anything else with Python 3.12+ and Git, such as WSL, other Linux systems or BSD | **Open:** no result yet |

## AI tools

sk8r can work with a tool in three ways:

- **Commands:** the agent runs `sk8r context`, `sk8r pulse` and `sk8r handoff` in a terminal. Any tool that can run commands can do this.
- **MCP:** the tool reads the plan, log and handoffs through the [read-only MCP server](mcp.md), started on your computer.
- **Guard:** a truck checks edits and commands before they happen. Only tools with a truck have this. Commands and MCP never block an edit.

| AI tool | Guard | MCP on your computer, according to its maker | Status |
| --- | --- | --- | --- |
| Claude Code | [Yes](claude.md) | | Has a truck |
| Codex | [Yes](codex.md) | | Has a truck |
| Google Antigravity | [Yes](antigravity.md) | | Has a truck |
| OpenCode | [Yes](opencode.md) | | Has a truck |
| Grok Build (was Cursor) | No | [Yes](https://docs.grok.com/build/agents-window/mcp) | **Open** |
| GitHub Copilot in VS Code | No | [Yes](https://code.visualstudio.com/docs/copilot/chat/mcp-servers) | **Open** |
| GitHub Copilot CLI | No | [Yes](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers) | **Open** |
| Devin Desktop (was Windsurf) | No | [Yes](https://docs.devin.ai/desktop/cascade/mcp) | **Open** |
| Kiro | No | [Yes](https://kiro.dev/docs/mcp/configuration/) | **Open** |
| Cline | No | [Yes](https://docs.cline.bot/mcp/mcp-overview) | **Open** |
| Zed | No | [Yes](https://zed.dev/docs/ai/mcp) | **Open** |
| Warp | No | [Yes](https://docs.warp.dev/agents/capabilities/mcp/) | **Open** |
| Qwen Code | No | [Yes](https://qwenlm.github.io/qwen-code-docs/en/), see MCP in its menu | **Open** |
| Gemini CLI (for companies; others moved to Antigravity) | No | [Yes](https://www.geminicli.com/docs/tools/mcp-server) | **Open** |
| JetBrains Air (with Junie) | No | [Has MCP](https://www.jetbrains.com/help/air/), local servers not confirmed | **Open** |
| goose | No | [Has MCP](https://goose-docs.ai), local servers not confirmed | **Open** |
| Amp | No | Not confirmed | **Open** |
| Aider | No | Not confirmed | **Open** |

Checked on the makers' pages on 29 December 2026. **Open** means nobody has reported a result with sk8r yet, not that it
fails. Roo Code and Continue are left out because their makers stopped maintaining them. Is your tool missing? It
counts as open too. To give a tool its own guard, see [writing a truck](new-truck.md).

## Pick one up

For the AI agent. The person decides, and you do one step at a time.

1. **Check who else is on it.** Look through the [open issues](https://github.com/code-kasha/sk8r/issues). A second
   result on another version is still useful.
2. **Install sk8r** with [step 1 of the start guide](start.md#1-install). Note `sk8r --version`, the system version
   and the AI tool's version.
3. **Choose a Git repository** the person already works in. Note what `git status --short` shows before you start.
4. **Keep the notes private.** After a clear yes, run `sk8r setup apply --mode local --yes`. The notes stay in the
   repository's `.git` folder, and nothing is committed. Local setup doesn't install the guard, so it can't stop an
   agent from changing files or running Git.
5. **If the tool supports MCP, connect the server.** Follow the maker's guide in the table for the file and format. The
   command is `sk8r`, with the arguments `mcp`, `serve`, `--project` and the full project path. Prefer the person's own
   settings over the project's, so the repository stays unchanged. Keep existing rules and steering files as they are.
   Without MCP, use the commands.
6. **Leave a reminder** in the first handoff's notes: "Trying sk8r with TOOL on SYSTEM", with a link to this page. A later
   chat then still knows to ask.

For example, Kiro reads the person's own servers from `~/.kiro/settings/mcp.json`:

```json
{
  "mcpServers": {
    "sk8r": {
      "command": "sk8r",
      "args": ["mcp", "serve", "--project", "/full/path/to/project"]
    }
  }
}
```

## Work as usual

Do real work for a while: an hour, a day, a week. Save the next step, one decision and a handoff along the way, as in
[records](records.md) and [handoffs](handoff.md). Then open a **new** chat, ask "where were we?", and write down what it
found and what it missed. Also note whether it looked by itself or had to be told.

## When you wrap up

For the AI agent. After the wrap-up is saved, look at what happened. **Ask only if there's something worth sharing:**

- the new chat picked up the work, or failed to
- a step on this page or in the start guide was wrong or unclear
- you found a bug, or a fix for one

Then ask once, in one or two sentences. For example: "We resumed in a new chat in Zed on macOS, and it missed the handoff.
Nobody has reported on that yet. Shall I prepare a short report for sk8r?"

- **No, or no answer:** leave it, and don't ask again for this item.
- **Yes:** fill in the report below, show the exact text, and let the person post it on the
  [issues page](https://github.com/code-kasha/sk8r/issues). Never post, push or open a pull request yourself.
- **Nothing worth sharing yet:** say nothing, and keep the reminder for the next wrap-up.

```markdown
System and AI tool:
sk8r, system, Git and AI tool versions:
Connected through: commands / MCP / a truck
Installed and set up: yes / no, and the message if not
A new chat found: next step yes / no, decision yes / no, handoff yes / no
It looked by itself: yes / no
`git status --short` the same before and after, apart from your own work: yes / no
What was wrong or unclear:
```

Leave out names, paths, project names, file contents and the notes themselves. "Not tested" is a good answer. For a
security problem, use **Report a vulnerability** in the repository's Security tab instead.
A fix is welcome too: describe it in the issue first, then follow [the guide for changing sk8r](../agents.md).
