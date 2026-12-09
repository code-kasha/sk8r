# Project records reference

## Project status

`sk8r status` reports the checkout (branch or detached HEAD, uncommitted changes), where the
plan was read from, progress per phase, the current phase, next tasks per teammate, branch
locks and plan warnings.

The generated briefing shows the first five warnings. `sk8r status` shows the full list.

If top-level checklist tasks fall outside counted sections, adoption shows a warning in its preview, and refresh
and `sk8r status` include it in their warning lists. Look for `uncounted-tasks` when some tasks are omitted or
`no-counted-tasks` when all are omitted. The warning points to the first affected `##` heading, or to the first
omitted checkbox if it has no heading. Ask your AI to move the tasks below a `##` heading starting with a counted
prefix (`Phase ` or `Before Phase` by default), or add the heading title to `[pack] phase_prefixes`.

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

## Context pack

Adopt the workflow with `sk8r pack init --dry-run`, then `sk8r pack init --yes`
after reviewing the numbered plan. `--json` emits a machine-readable plan.
Without `--yes`, an interactive terminal asks once; noninteractive execution refuses.
Dry runs write nothing.

`--plan PATH` and `--pack PATH` choose paths when the project has not configured
them. Existing configured values win and are reported. Adoption detects `TODO.md`
or `todo.md`, or creates a minimal phased list. Existing task lists and handwritten
pack content are preserved. It creates or extends `sk8r.toml`, adds a marked
start-here block to `AGENTS.md`, and creates or extends `CLAUDE.md` so Claude loads it. On the records
branch it refreshes the briefing without staging. On a feature branch, the preview names the records
branch and tells you where the adoption files must land. After approval, commit the files on the
records branch or merge them there through your usual workflow so `sk8r status` can read them and
`sk8r pack` can refresh the briefing on that branch.
The packaged briefing includes agent rules, next task, open questions and trimming
rules for the 10 KB snapshot.

Explicit `--hook` installs or integrates the advisory pre-commit stanza, respecting
`core.hooksPath`. `--remind claude` merges the project reminder into
`.claude/settings.json`. Both are optional; see [hooks](hooks.md).
Every write is journalled: `sk8r undo --yes` restores unchanged destinations and
leaves files edited since adoption alone.

`sk8r run --pack` includes adoption in its one-approval plan. The user default
`[pack] adopt = true` enables that choice (default false). Hooks require explicit
`pack init` options and are never implied by this default.

`docs/context-pack.md` is the briefing a new AI session reads first. `sk8r pack` refreshes the
generated block between its two marker lines with the same facts as `sk8r status`, on the
records branch only, and keeps every other byte of the file. The block changes only when the
plan's facts change, so a committed pack stays current; `pack.recent_commits` (default 0)
adds a commit list, which then changes the pack with every commit. `pack.max_task_chars`
(default 0, no limit) cuts longer task titles with an ellipsis, keeping each `file:line`
reference, so long task lines do not fill the size budget. `sk8r run` offers `sk8r pack init`
only to a project without a context pack.

```text
sk8r pack              refresh the block (never stages)
sk8r pack --dry-run    show the block that would be written
sk8r pack --check      exit 3 if the block is stale, 0 if current
```

Markers must each be alone on a line, starting in the first column. With readable records on another
branch, refresh skips and exits 0.

### The master model and the other models

In a terminal, `sk8r pack init` first asks which **one** model is the project's master, then which
other models will work on it. Each question lists common models and takes other names, such as a
local model's; Enter skips. An answer given with `--master` or `--model` isn't asked again. With
`--yes`, `--dry-run`, `--json` or no terminal it never asks, and `--json` writes only together with
`--yes`:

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
- `sk8r team init` adds the full [team agreement](team-reference.md#the-agreement-sk8r-team-init-and-sk8r-team-refresh) for code projects with several
  models; it replaces the master lines in the start-here block.

**The instructions are the same for every model.** They live in `AGENTS.md`, which Codex, Grok,
OpenCode, Antigravity and Kiro read, according to their documentation in December 2026. The app that
runs a model reads the file, so a local model gets the instructions when its app does. Claude Code
skips `AGENTS.md` when there is a `CLAUDE.md`, so `pack init` makes `CLAUDE.md` import it with
`@AGENTS.md`. A `CLAUDE.md` that already does, or a project with `entry_files = []`, is left alone. A
mention in a code example or a comment is not an import. When it is not clear whether one of sk8r's
markers is part of an example, nothing is written. A `CLAUDE.md` that is a symbolic link is never
written to. If a file to change is hard-linked (the same file under two names), `pack init`, `pack`,
`team init` and `team refresh` refuse before writing anything, because replacing it would separate the two. Only the
refresh of a hard-linked pack at the end of `pack init` is skipped instead, with a message. Windows line endings are kept.

`sk8r run --pack` does not ask about models; run `sk8r pack init` afterwards to add them.

### Projects that are not code: `sk8r pack init --general`

For an everyday project, such as a job search, a learning plan or a manuscript,
`sk8r pack init --general` adopts the light setup: the briefing, a plan and a dated log, with no run
profiles, tests, lint or step branches. The adoption uses the same preview, approval and undo as the
code setup. See [Everyday projects](general-projects.md).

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
