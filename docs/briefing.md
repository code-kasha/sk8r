# The project briefing

Before opening a fresh chat, update the handwritten briefing and plan, check `sk8r status` and refresh the
generated block with `sk8r pack`. See [first-time setup](start.md#set-up-your-first-project).
When enabled, the [Pulse](pulse.md) opens the generated block with the current work and Next, or the
reason the Pulse needs attention.

## Keep the briefing current when you commit

The optional pre-commit hook refreshes the briefing from the staged plan on the records branch.
The current hook can also refresh the Pulse and refuse a records commit if the staged Pulse is flatlined.
See [how to fix a refusal](pulse.md#when-sk8r-stops-you).

### Add a hook

Run `sk8r pack init --hook --dry-run` to see what will change. Then run the same command with
`--yes` in place of `--dry-run` after you approve the plan. To include the Claude Code reminder,
add `--remind claude` to both commands. Use `sk8r undo --dry-run` to see what sk8r can reverse.

If you installed the sk8r hook before 1.6.0, its advisory behavior continues until you reinstall it.
Use the same preview and apply commands above to replace the managed sk8r block. Add `--no-pulse` if you
want to skip Pulse setup during reinstallation. For a manually integrated hook, use
[`sk8r hook show`](#add-it-by-hand) to review the new stanza.

Git runs the hook on Windows (with Git for Windows) and Linux. macOS testing is limited to GitHub Actions.
sk8r has yet to be tested on a real Mac.
See [where sk8r works](../README.md#where-it-works).

### Check the briefing by hand

Run `sk8r pack --check` from your project folder. If the command says the briefing is stale, run `sk8r pack`,
review the change and commit it. Run this from the records branch, usually `main`.

## Chat length warning

sk8r warns once per chat until it is compacted. You can say “wrap up” at any point.
The AI follows the project's wrap-up rules. On a team, every thread saves its work, updates links,
and provides a change note with the commit, test results and open questions. Builders and managers
propose task-list updates for the lead to write. Review the proposed first message for your next
chat and choose which topics to carry forward. [Team wrap-up rules](agents.md#wrap-up).

If the chat is compacted first, the hook asks your AI to re-read the Pulse, the plan and the last log entries.
It includes the Pulse line when available and the transcript path when the tool supplies a usable one. The
warning can appear again after compaction.

Compaction summarises earlier messages and can lose details. Models can also miss information farther
from the ends of a long input. [Claude Code on compaction](https://code.claude.com/docs/en/how-claude-code-works#when-context-fills-up)
· [Liu et al., TACL 2024](https://aclanthology.org/2024.tacl-1.9/)
· [Chroma, Context Rot, 2025](https://www.trychroma.com/research/context-rot)

### Turn it on or off

This is an early feature for Claude Code and Codex. In T3 Code 0.1.16 on Windows, the warning appeared in chats with
both. Codex runs the hook only after you [trust it](#approve-the-codex-hook). T3 Code 0.1.14 and 0.1.15 don't show
warnings from Codex.

Ask your AI to run the preview in your Git project. Review it before asking the AI to apply it. Use `codex` in
place of `claude` for Codex.

```text
sk8r context install claude --dry-run
sk8r context install claude --yes
```

Restart your chat app if it was open when you installed sk8r, so it can find `sk8r-context-hook` on PATH. Open a
new chat after adding the hook. Claude Code uses `.claude/settings.local.json`. Codex uses `.codex/hooks.json`.
Antigravity (`agy`) uses `.agents/hooks.json` (key `sk8r-context`) for the `SessionStart` Pulse and handoff hook;
Antigravity chat-length warnings are planned for after 1.9.0.
Installation also adds a [chat-start hook](pulse.md#chat-start-hook) for the Pulse. If you installed the hooks
with sk8r 1.7.0, run the same preview and apply commands to add the compaction reminder. `sk8r doctor` can tell
you whether the project has the current hooks.

#### Approve the Codex hook

1. Open the project in the Codex CLI and approve the project trust prompt.
2. Run `/hooks`. Review and trust the `UserPromptSubmit` and `SessionStart` hooks that run `sk8r-context-hook codex` from
   `.codex/hooks.json`. Codex asks again if the definition changes. [Codex hook trust](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)

To remove both sk8r context hooks, preview and apply the removal. Other settings and hook entries are preserved. If sk8r
finds an edited or duplicate copy of its hook, review the settings file before making further changes.

```text
sk8r context remove claude --dry-run
sk8r context remove claude --yes
```

### How sk8r estimates the warning point

By default, the hook warns at 200,000 tokens or 75% of the estimated compaction point, whichever comes first.
You can also [set the warning point yourself](#chat-length-settings).

To estimate the compaction point, sk8r uses the tool's setting or a recorded window with a known rule first,
then your project compaction setting, then the minimum of
at least three comparable recent local automatic compactions, then the bundled model estimate, then 100,000
tokens. The last completed turn supplies the token count, so an unusually large turn can reach compaction
before the warning appears. [Claude Code's auto-compact window](https://code.claude.com/docs/en/model-config#compaction-near-400k-on-a-1m-model)

In T3 Code, set **Settings → Providers → Advanced → Compact idle threads** to **Never** to turn off T3's idle
compaction. In the Claude provider's settings, set **Auto-compact after** to **1,000,000** tokens. On a
model with that much room, the default sk8r warning still comes first at 200,000 tokens. These options come
from the T3 Code docs. We haven't tried these two settings ourselves. [T3 Code's Claude provider guide](https://github.com/pingdotgg/t3code/blob/main/docs/user/providers-claude.md#compact-long-conversations)

These are tool and model observations checked on 2026-12-08. Window sizes and compaction points can vary with
settings, tool version and where the chat runs.

| Model | Tool and host | Compaction point and evidence |
| --- | --- | --- |
| `claude-opus-5-5` | Claude Code / T3 Code | **Observed** 365K–384K across 15 automatic events, median 368K |
| `claude-sonnet-5-5`, `claude-haiku-5-5` | Claude Code / T3 Code | **Unknown** for these sessions, with no automatic events recorded |
| `gpt-6.2-sol` | Codex / T3 Code | **Observed** once at 451,919 tokens. The 475K meter implies about 450K |
| `gpt-6.1-terra` | Codex / T3 Code | **Inferred** about 450K from the 475K meter |
| `gpt-6.2-astra` | Codex / T3 Code | **Inferred** about 245K from the 258.4K meter |
| `gemini-4-hydrogen` | Antigravity / T3 Code | **Unknown** with no window recorded |
| `grok-4.7` | Grok Build | **Documented** default of 85% of the window. The effective window here is **unknown** |
| `qwen3.5:9b`, `bonsai-2:27b` | Ollama | **Unknown** without checking the runtime window. Ollama trims overflow instead of compacting the chat |
| `qwen3.5-128k` | Ollama | **Observed** runtime window of 131,072 tokens with `num_ctx` configured |

[Codex 0.174.0 rule](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/protocol/src/openai_models.rs)
· [Grok Build sessions](https://docs.grok.com/build/features/sessions)
· [Ollama context length](https://docs.ollama.com/context-length)

### Send us your numbers

We can't test every model. Run the command below to see a sample of recent automatic compactions. The report
shows the tool, model, recorded tool versions, event count, minimum, median, maximum and checked date. It
excludes chat text, prompts, paths and session IDs. sk8r refreshes its private local estimates when you run
this command or install a hook. You decide whether to share the output.

```text
sk8r context observed
sk8r context observed --tool claude --json
```

Send numbers with the tool version, host and model in the
[Context limit report](https://github.com/code-kasha/sk8r/issues/new?template=context_limit_report.yml).
A vendor citation is also welcome. To update a bundled estimate, send a pull request to
[`src/sk8r/data/context-limits.toml`](../src/sk8r/data/context-limits.toml) with the supporting evidence.

## Reference

### Project status

`sk8r status` reports the checkout (branch or detached HEAD, uncommitted changes), where the
plan was read from, progress per phase, the current phase, next tasks per teammate, branch
locks and plan warnings. In the folder above your projects, it shows [what's next in each of them](overview.md) instead.

When enabled, the Pulse comes first. See the [Pulse warnings and JSON fields](pulse.md#reference).

Status also checks `HANDOFF.md` in the working folder at the top of the project. It names up to five
issues left and says how many more there are. A `done` or `dropped` issue needs a result to count as
settled. If the `Reconciled` line is empty, compare the handoff with the plan first. If the file
holds a plain handoff, status asks you to read it. To follow progress from the workspace, [track the handoff](workspace-handoffs.md#track-it-in-the-workspace).

An unreadable handoff gives a `handoff-unread` warning. An empty or missing file adds nothing.
JSON includes `handoff` for a readable, nonempty file, with `total`, `left`, `titles` and `new`.
Plain handoffs have zero issues. The generated briefing stays the same.

The generated briefing shows the first five warnings. `sk8r status` shows the full list.

With no top-level tasks under `[pack] phase_prefixes`, count all `##` sections, including initial tasks
under **Tasks**. Otherwise count matching sections only. Adoption, refresh and status warn with
`uncounted-tasks`, the omitted open count and the first affected heading or checkbox. Move those tasks under
a counted prefix (defaults `Phase ` and `Before Phase`), or add the heading to `[pack] phase_prefixes`.

On the records branch, `sk8r status` also rebuilds the context pack's generated block in memory, writing nothing, and
reports `briefing-stale` when it differs from the file, so you know to run `sk8r pack`. It reports
`briefing-unavailable` when the block cannot be rebuilt, for example when a marker is missing.

**The records branch.** Ask your AI to set `[project] records_branch` if you need to choose it. When it is not set, sk8r uses the
local `main` branch if it exists, otherwise `master`, otherwise the branch you have checked out
(even before its first commit); `sk8r config check` marks that choice `(inferred)`. A detached
HEAD in a repository with neither `main` nor `master` needs the setting: `status` says so, and
`pack` and the commit hook skip. A configured branch that does not exist keeps its error in
`status` and its `records-branch-missing` warning in doctor.

On any other branch, `sk8r status` reads the records branch's committed `sk8r.toml` and plan
without switching. If `sk8r.toml` exists in the working tree and is missing from the records branch,
`sk8r status` and `sk8r pack` explain how to land it there or choose a different records branch.
Doctor reports this as `records-config-missing`. `sk8r status --json` gives the same facts as one
versioned object. It never writes.

Status JSON version 1 includes `task_list.available` and `task_list.suggestion`. When the default
plan is absent, status suggests `sk8r pack init`. An explicitly configured plan or briefing that is
missing produces a doctor warning. Pack refresh skips absent default files.

### Context pack

Preview with `sk8r pack init --dry-run` (`--json` for a machine-readable plan). Approve interactively
or with `sk8r pack init --yes`; a noninteractive run requires approval.

`--plan PATH` and `--pack PATH` select paths unless already configured. Adoption detects `TODO.md` or
`todo.md` or creates a minimal phased plan. It preserves the existing plan and handwritten briefing, extends
`sk8r.toml` and adds the start-here block in `AGENTS.md`. It creates `CLAUDE.md` when you pass
`--claude-md` or list it in `[agents] entry_files`. The default 10 KB briefing includes rules, next task,
open questions and trimming guidance.
Setup also adds a [Pulse](pulse.md#set-up-a-pulse) by default. Use `sk8r pack init --no-pulse` to skip it.

Adoption refreshes without staging on the records branch. Elsewhere the preview names the branch where
the files must land. `sk8r undo --yes` restores unedited destinations. See [hook options](#what-the-hook-uses)
for `--hook` and `--remind claude` with `core.hooksPath` and `.claude/settings.json`.

`sk8r run --pack` includes adoption in its one-approval plan. The user default
`[pack] adopt = true` enables that choice (default false). Hooks require explicit
`pack init` options and are never implied by this default.

`sk8r pack` refreshes the marked block in `docs/context-pack.md` on the records branch, using the same
facts as `sk8r status`. It can also refresh the Pulse's in-progress list in the root plan.
`pack.recent_commits` (default 0) adds a list that changes with each commit.
`pack.max_task_chars` (default 0, unlimited) truncates titles with an ellipsis, keeping `file:line`.
`sk8r run` offers adoption only when a context pack is absent.

```text
sk8r pack              refresh the block (never stages)
sk8r pack --dry-run    show the block that would be written
sk8r pack --check      exit 3 if the block is stale, 0 if current
```

Markers must each be alone on a line, starting in the first column. With readable records on another
branch, refresh skips and exits 0.

#### The master model and the other models

In a terminal, `sk8r pack init` asks for one master, then other models. Choose a listed model, type a name
or press Enter to skip. `--master` and `--model` answer the prompts. `--yes`, `--dry-run`, `--json` or no terminal
suppresses questions. JSON mode writes only with `--yes`:

```text
sk8r pack init --master claude-opus-5-5 --model gpt-6.2-sol --model qwen3:8b --yes
```

- The master is saved as `[agents] lead`, and every model as a `[teammates.<key>]` table. To replace a configured
  master, tell your AI to update `lead`, show you the change, and run `sk8r pack init` again, which also updates
  `AGENTS.md` and the team agreement. `--model` on a later run adds models. Doctor warns `master-stale` when `AGENTS.md` and
  `sk8r.toml` name different models.
- A custom name starts with a letter or digit and uses letters of any language, digits, single spaces and
  `. _ : / @ + -`, up to 100 characters. Quotes, commas, backticks and other special characters are
  refused, because the name is also written into the plan and the instructions.
- In `sk8r.toml`, `agents` and `teammates` must be tables with one setting per line. sk8r does not add
  to an inline table such as `agents = { lead = "x" }`; it says how to change it.
- This records who does what. It does not start, install or connect to a model, or choose the model
  for a chat.
- `sk8r team init` adds the full [team agreement](agents.md#the-agreement-sk8r-team-init-and-sk8r-team-refresh) for code projects with several
  models; it replaces the master lines in the start-here block.

Codex, Grok, OpenCode, Antigravity and Kiro read `AGENTS.md` according to their December 2026 docs.
A local model depends on its host. Claude Code reads `AGENTS.md` when there is no `CLAUDE.md` in the
project folder or above it. If the project has only `AGENTS.md` and a parent folder has `CLAUDE.md`,
Claude Code can miss the project's rules and the workspace's `AGENTS.md`. `sk8r doctor` names the parent
file and suggests adding `@AGENTS.md` there or removing it.

For older Claude Code versions, use `sk8r pack init --claude-md` to add the `@AGENTS.md` pointer.
`pack init` preserves handwritten content in an existing `CLAUDE.md` and keeps an existing import.
An explicit `[agents] entry_files = []` leaves `CLAUDE.md` alone unless you pass `--claude-md`.
Code or comments do not count as imports, and ambiguous markers stop the write. Symlinked `CLAUDE.md`
stays untouched. `pack init`, `pack`, `team init` and
`team refresh` refuse hard-linked destinations before writing, except that `pack init` can finish and
skip only the final pack refresh with a message. Windows line endings are preserved.

`sk8r run --pack` does not ask about models; run `sk8r pack init` afterwards to add them.

#### Projects that are not code: `sk8r pack init --general`

`sk8r pack init --general` uses the same adoption and undo, with a briefing, plan and log and without run
profiles, tests, lint or step branches. See [the everyday workflow](general-projects.md).

- The briefing comes from a general template: *What this project is*, *Where things live* (each
  place outside the folder and what it holds), *Current state*, *Rules for sessions*, *Next step* and
  *Open questions*. Its rules say to back up anything outside the folder, and check the backup is
  complete, before changing it.
- A new plan starts with a task to describe the project. Its second task records the next action in a notes-only project,
  or asks for a verified backup when `[folders]` declares outside folders.
- The log is found (`log.md`, `LOG.md` or `docs/log.md`, exact spelling kept) or created as
  `log.md` with a first dated entry; `--log PATH` chooses another path.
- `sk8r.toml` gains `kind = "general"` and `log` in `[project]`. The log counts as a record.
- `AGENTS.md`'s start-here block tells a session to save what you want to keep in the project's files, not in a memory of its own,
  and to read the briefing, the plan and the latest log
  entries, back up before changing anything outside the folder, and record what it did in the log.

In a general project, `sk8r doctor` stops after the repository and records checks and reports
`project-general` (ok), `log-missing` (warn) when the configured log is gone and
`general-run-profiles` (warn) when `sk8r.toml` still has run profiles; it runs no trust, launcher,
profile or T3 checks. `sk8r run` refuses and points to `status`, `pack` and `doctor`. Adoption
refuses a `sk8r.toml` with `kind = "code"` or with run profiles.

### Add it by hand

`sk8r hook show` prints the shell wrapper and instructions. Use `--json` for the same information as data.
Make sure sk8r is on PATH so Git can find it. Inspect `git config --get core.hooksPath`
and `git rev-parse --git-path hooks`; respect the configured hooks directory.
Ask your AI to show the proposed change before it writes the hook. If pre-commit already exists, have the AI add
the wrapper's if/else stanza before its final exit and preserve its existing checks and failure policy. Otherwise
have it save the wrapper as pre-commit in that directory and make it executable on POSIX. Never overwrite an
existing hook. The wrapper warns when sk8r is unavailable and propagates exit 4 for a Pulse refusal.

### What the hook uses

`sk8r pack init --hook` respects `core.hooksPath`. It adds a marked block before the final `exit`
in a supported shell hook, creates a wrapper if there is none, or gives manual instructions for
other hooks. `--remind claude` adds the reminder to `.claude/settings.json`, preserving other
settings and hook entries. sk8r keeps undo history for these changes.

`sk8r pack --hook` reads staged settings, plan and pack only. It refreshes on the
configured or [inferred records branch](#project-status), including an unborn branch, when the index is free of
conflicts and the pack's working bytes exactly match its staged bytes. Unstaged
pack changes (including newline conversion) cause a warning and skip. A partially
staged plan contributes only its staged version. Pulse refresh also updates the working plan and stages it
when the working plan matches the staged plan apart from line endings. It skips the refresh if the plan has
unstaged changes or the Pulse was edited by hand.

On the records branch a flatlined Pulse refuses a commit that includes staged record changes, including plan
files and settings that affect the records. The wrapper passes through exit 4 for this refusal. Other sk8r
hook failures are advisory. With a flatlined Pulse and no staged record changes, the hook skips the
briefing refresh and lets the commit proceed.

The hook uses `git hash-object -w --stdin` and `git update-index --cacheinfo` with the inherited environment
and Git's locks, updating only the pack entry and bypassing clean filters. It rechecks index and branch
before writing, checks pack bytes, then rechecks before staging. It assumes one writer. A staging failure
can leave a refreshed pack unstaged. sk8r leaves Git locks alone. With `recent_commits`, the list ends
before the current commit.

### Chat length settings

`sk8r context install claude|codex|agy` and `sk8r context remove claude|codex|agy` take
`--project <directory>`, `--dry-run` and `--yes`. sk8r records changes for `sk8r undo`. Both synchronous
hooks have a one-second host timeout. For Claude Code and Codex, `UserPromptSubmit` gives the person a warning and reminds the AI
to follow the project's wrap-up rules, and `SessionStart` adds context [at chat start and after compaction](pulse.md#chat-start-hook).
For Antigravity (`agy`), `SessionStart` adds the Pulse and handoff at chat start.
See [Codex hook approval](#approve-the-codex-hook).

Set `context.warn_at_tokens` in `sk8r.toml` to choose the warning point for both tools. Your value takes
priority even if it is higher than the estimated compaction point. The hook falls back to its default warning
if this value is invalid. Use `context.compaction_tokens` to supply a compaction point for a tool and model.
Each setting takes a positive integer token count. Quote model IDs that contain dots.

```toml
[context]
warn_at_tokens = 200000

[context.compaction_tokens.codex]
"gpt-6.2-sol" = 450000
```

`sk8r context observed [--tool claude|codex] [--json]` reports aggregate observations. It and installation read
up to 64 recently modified transcripts per tool for automatic compactions from the last 30 days. They read
one record at a time, skipping records over 8 MiB. The observation command reports the results found so far
if the scan reaches its five-second time limit. The partial-scan notice goes to standard error.
The cache retains only a hashed profile key, the lowest of at least three comparable observations, and its expiry.
Comparisons use the model and runtime, including the window when the tool records it. Claude Code transcripts
without a window are grouped by project and entry point. Tool version is reported separately. At prompt time,
the hook reads the current transcript and the private cache. Other transcripts are scanned only during refresh.

### Optional Claude Code adapter

`sk8r remind claude --show-config` prints a settings snippet and its destination.
Ask your AI to propose the merge into `.claude/settings.json`, keeping other settings and hooks. Review it before
the AI writes it.
It writes no settings. The command consumes event JSON on stdin. For example:

```json
{"hook_event_name":"PostToolUse","tool_name":"Bash","cwd":"/path/to/repo","tool_input":{"command":"git commit -m done"},"tool_response":{"stdout":"committed","stderr":"","interrupted":false}}
```

Only a supported successful PostToolUse Bash event on the records branch with a
stale pack emits JSON containing `hookSpecificOutput.hookEventName` set to
`PostToolUse` and `additionalContext` suggesting `sk8r pack`, review and a refresh
commit. It never refreshes or commits. Current packs, absent config, failures,
other tools and malformed events produce no output and exit 0.

Contract verified 2026-11-15 against Anthropic's official
[hooks reference](https://code.claude.com/docs/en/hooks#posttooluse): PostToolUse
means the tool succeeded, stdin includes tool_input and tool_response, and
hookSpecificOutput.additionalContext adds model context. Bash response fields can
vary; explicit nonzero exit_code/exitCode, isError or interrupted flags are rejected.
Unknown non-object responses are skipped. The successful event is the primary
success signal, not stdout text.

Command matching is a heuristic: only a simple `git commit ...` is recognized.
Compound commands, `git -C`, wrappers and aliases are skipped. It does not prove
that a commit happened or identify a different checkout selected by shell code.
No live Claude session was used to verify delivery.

### Portable routine for other agents

After a commit, run `sk8r pack --check` on the records branch. Exit 3 means refresh with `sk8r pack`, review,
commit and recheck. Investigate exit 1 or 2. Elsewhere exit 0 can mean it skipped. Use `sk8r status` to report
refresh or size warnings. This routine needs no Codex or T3 integration.

The generated source label matches normal `sk8r pack` on the records branch.
When the facts match, a hooked refresh and a working-tree refresh produce the
same bytes, so a subsequent `pack --check` stays current. Staged facts can still
differ from unstaged plan or settings changes.
