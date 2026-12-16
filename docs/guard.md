# sk8r-guard: a life jacket for your projects

> **This is a life jacket, not a lock.** It's here to prevent accidents, like an AI changing the wrong project. It's very
> easy to get around. Please don't. If you know what you're doing and it's in your way, take it off.

It works in Claude Code, Codex and Antigravity (`agy`), and it's optional. It only ever stops an AI, never you.

## What it stops

| The accident | What happens |
|---|---|
| An AI changes your team's rules: `sk8r.toml`, `AGENTS.md`, or a file such as `CLAUDE.md` that points to them | It's stopped, unless you asked for the change |
| An AI writes in a project other than the one you opened the chat in | It's stopped. It plans the change and hands it over, or offers to do it. You choose |
| An AI deletes or moves a whole project, or its Git history | It's stopped. If you want that done, do it yourself |

Everything else goes ahead. The AI can read anything, run commands and work in its own project as usual.

<a name="set-it-up"></a>

## Put it on

In a terminal, run the line for the AI you use:

```text
sk8r guard install claude
sk8r guard install codex
sk8r guard install agy
```

It shows what it will add to that tool's settings and asks first. **Codex needs one more step:** open Codex, type `/hooks`, and
trust `sk8r-guard-hook`. Until you do, Codex ignores the guard. Antigravity stores its hooks in `~/.gemini/config/hooks.json`;
sk8r backs up the previous file in its local state folder before editing and touches only its own `sk8r-guard` and `sk8r-cost` keys.

That's all. It now covers every project on this computer that has a `sk8r.toml`. Other folders are left alone.

To see it work, open a chat in one project and ask for a new file in another. The AI should stop, then give you a plan and a choice.

## See estimated chat usage

Run `sk8r cost` for the current chat or `sk8r cost --since 7d` for recent averages. Use `sk8r cost --chat <chat-id>`
to see the report for a specific recorded chat. If the current chat ID is unavailable, the report labels the fallback
to the latest recorded chat. Run `sk8r cost clear` to delete local measurements.

With the guard hooks installed, measurement is on by default in sk8r projects and workspaces. The recorder keeps local
metadata for 30 UTC days. Set `measure = "off"` under `[budget]` in `sk8r.toml` to stop recording. The installed recorder
hook still starts Python on each matched Read or shell call. Measurement is best effort and may skip events when the
machine is busy.

**Measured**

- Instruction files a new chat loads, estimated from file size. For Claude Code, this includes `CLAUDE.md` files and
  their `@imports`. When the working directory and its ancestors have no `CLAUDE.md`, Claude Code falls back to
  `AGENTS.md` in those directories. For Codex, the estimate includes `AGENTS.md` from the Git root to the working directory.
  For Antigravity (`agy`), it includes `AGENTS.md` and `GEMINI.md` from the Git root to the working directory.
- The exact byte size of sk8r's own start hook output.
- The exact line range returned by Claude Code's `Read` tool or Antigravity's `read_file` tool, such as lines 200–250 of `log.md`.
- Estimated simple shell reads such as `cat log.md`, `type log.md`, `head -n 20 log.md`, `sed -n '20,40p' log.md`,
  `Get-Content log.md -TotalCount 20`, or `rg -n 'startup' log.md` on one file.
- The size of sk8r command output, such as `sk8r pulse` or `sk8r brief`, when the shell hook supplies the output.

**Outside measurement coverage**

- The tool's system prompt, tool list, MCP instructions, memory files, and skill lists.
- Files you @-mention, pasted text, attachments, and images.
- Web searches and fetched pages. A real chat about headphones used about 95,000 tokens, almost entirely from web
  results. The recorder captured none of that web usage.
- Chat history re-sent each turn, model replies, and thinking.
- Compound shell commands such as `cd docs && cat a.md` or `grep x f | head`.
- Subagents' reads, other tools, projects outside sk8r, and projects marked private in a workspace map.

All token figures are byte counts divided by four. Check your tool's `/context` for actual context usage.

## Take it off

- **For one project:** add `guard = "off"` under `[agents]` in its `sk8r.toml`. It counts at once.
- **Completely:** `sk8r guard uninstall claude`, `sk8r guard uninstall codex` or `sk8r guard uninstall agy`.

## When it stops something

The AI gets the reason, and you'll see something like this:

```text
sk8r-guard stopped this. C:\projects\travel-blog\about.md is in project C:\projects\travel-blog. This chat started in
C:\projects\recipes. Plan the change and write a handoff the person can paste into a new chat in C:\projects\travel-blog,
or offer to do it here. Only if they say to do it here, run `sk8r guard allow "C:\projects\travel-blog"` on its own and
try again.
```

**If it's about another project,** the AI should tell you what it found, make the plan, and give you two choices:

1. **Start a chat in that project.** The AI writes a handoff, so the new chat knows what to do: a message you paste, or, from a
   [planning chat](#workspace), a file in the project. This is the better
   choice for real work, because the new chat reads that project's own rules and plan.
2. **Let it do the work here.** Say "yes, do it here". It runs `sk8r guard allow` with the folder's name, where you can see it, and carries on.
   That counts for this chat only, and only when the command is run on its own.

**If it's about your rules** and you asked for the change, you don't have to do anything. The AI runs `sk8r guard allow rules` and carries on.

**If you didn't ask for any of it,** the guard just did its job.

<a name="workspace"></a>

## A chat above your projects

Do you keep your projects in one folder? Open a chat there when you want an overview. It can read everything, so ask away:

- "What's next?" ([in all your projects](overview.md))
- "What's where?"
- "Which project uses Django?"
- "Give me the README from the first commit of version 1.4."

It's also the place to plan several things at once. Ask for an edit, and it does the thinking: it looks, makes the plan, and writes it into that
project's `HANDOFF.md`. That's the one file a planning chat may write in any project. Then open a chat in each project and tell it to start with the
handoff. [Track the handoff](workspace-handoffs.md#track-it-in-the-workspace) to see what is left when you return to the workspace.
If you'd rather have the edit made right there, say so.

A chat opened without any folder works the same way.

**If your rules changed anyway,** for example through a script the AI ran, Claude Code and Codex show one line that says so
(Antigravity records the change silently without a notice). Nothing is blocked. To look
at the change and undo it, run this in a terminal:

```text
sk8r guard restore
```

sk8r keeps the last ten versions of your rules, outside your project. You never have to approve anything, and changes you make
yourself are simply accepted.

<a name="what-it-can-and-cant-stop"></a>

## What it can't stop

- **Scripts and builds.** The guard reads the command, not what the script will do. `python tidy.py` can write anywhere.
- **Paths that only the shell knows.** It follows simple variables, but not a path that a loop or another command works out.
- **Git commands in another project,** such as `git reset --hard`.
- **Other AI tools.** It only works in Claude Code, Codex and Antigravity (`agy`).
- **An AI that allows itself** without your yes. The command is in the chat, so you can see it, but nothing prevents it.
- **Its own failures.** If the guard breaks, the write goes ahead — with a warning in Claude Code and Codex, and silently in Antigravity.

It isn't security. The AI runs as you, with your rights on the computer. If you need a real wall, give the AI its own user account, or
let it work in a separate copy. Either way, keep a backup.

<a name="why"></a>

## Why it works this way

**Why we built it.** We run several AIs across many projects, and a chat can write anywhere on the computer, not only in the project
you opened. One day, a single chat, opened in the folder above them, wrote into six of ours. It worked, but it was confusing, and if
you're new to this, you may not even notice that it happened.

**What we tried first.** The first version, in sk8r 1.7.0, tried to enforce the whole team agreement: which AI was writing, which files it
could create, and who had claimed the branch. You also had to approve every project before an AI could write there.

**What annoyed us.** We used it for a day. It stopped a command that only read files, and the first command of a new chat, because it
couldn't tell yet which AI it was. It locked a project that we had just asked an AI to set up. It kept the lead AI out of work that had been
handed over to it. These weren't accidents. They were jobs we had asked for.

Meanwhile, an AI that wanted to get around it could have done so with one line of Python. So it got in the way of honest work and
wouldn't have stopped anything else.

**What we removed.**

- The approval step
- Checking which AI is writing
- Blocking by file rights, records and claimed branches. They're still in your agreement, and `sk8r step check` still looks at them when
  you review a step
- The check when you commit
- Blocking when the guard itself fails

**What we kept.** The three accidents that can hurt and are easy to miss. The AI can pass the first two when you asked, because the guard
can't know what you asked for. The AI does, and having to stop and think is usually enough.

**Who it's for.** If you're new, keep it on. If you've been doing this for years, it may just be baggage. Toss it.

<a name="where-it-has-been-tried"></a>

## Where it has been tried

| | Claude Code | Codex |
|---|---|---|
| In its own command-line tool, on Windows | Yes | Deleting a project |
| In a T3 Code chat, on Windows | Yes | Yes |
| On Linux and macOS | Not yet, only sk8r's own tests | Not yet, only sk8r's own tests |

In the first trial, Codex deleted a whole test project: it had put the path in a variable, and the guard lost track of it. The guard follows
such variables now, but it shows why this is a life jacket and not a lock.

Tried it somewhere else? [Tell us how it went](https://github.com/code-kasha/sk8r/issues/new?template=platform_report.yml).

## Coming from 1.7.0

Run `sk8r guard install claude` once more. The old version told Claude Code to block every write if the guard couldn't run, and this takes
that out. Codex needs nothing. Your approved rules are kept as the first saved version.

## Reference

| Command | What it does |
|---|---|
| `sk8r guard status` | Shows whether the guard is on, and where. `--json` for facts |
| `sk8r guard install claude\|codex\|agy` | Puts it on. `--dry-run` only shows the change, `--yes` skips the question |
| `sk8r guard uninstall claude\|codex\|agy` | Takes it off |
| `sk8r guard restore` | Shows what changed in your rules, asks, and puts an earlier version back. The replaced files are kept. Run it yourself, in a terminal |
| `sk8r guard allow rules` | For the AI: you asked it to change the rules. Counts for this chat |
| `sk8r guard allow <folder>` | For the AI: you told it to do the work in this chat. Counts for this chat, and doesn't cover that project's rules |
| `sk8r guard approve`, `sk8r guard forget`, `sk8r guard check` | No longer needed. They do nothing, still accept their old options (`--agent`, `--json`), and 2.0 removes them |

**Which project is the chat's own?** The one that holds the folder you opened the chat in. Projects inside that folder are other projects.
A chat opened above your projects has none of its own, but can still write files that aren't in any project. Linked Git worktrees count as the same project.

**What counts as a project?** A folder with a `sk8r.toml`, or one listed in your workspace map (`.workspace/workspace.toml`). The computer's
temporary folder is never checked. Team rules are protected only where `sk8r.toml` has an `[agents]` section.

**Where the saved rules are:** in `guard.json`, beside [your defaults](run.md#reference). Files replaced by `restore` are in
`guard-evidence`, in sk8r's local state folder (`%LOCALAPPDATA%\sk8r` on Windows, `~/.local/state/sk8r` elsewhere).
