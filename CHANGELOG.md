# Changelog

All notable changes to sk8r are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and sk8r uses
[semantic versioning](https://semver.org/) from 1.0 onwards.

## [Unreleased]

## [1.9.0] — 2026-12-16

1.9.0: hand work over from a workspace, and see what's left.

**Updating from 1.8.0:** there is nothing to change in your projects. To track a handoff from your workspace,
[save it with a handoff ID and run `sk8r handoff track`](docs/workspace-handoffs.md). To turn on local chat usage measurement (`sk8r cost`),
reinstall the guard hooks with `sk8r guard install claude`, `codex` or `agy`.

### Added

- [Track project handoffs in a workspace](docs/workspace-handoffs.md). Save a plan in the project's `HANDOFF.md` and run `sk8r handoff track` from the workspace.
- Workspace `sk8r status` shows the date, reason and progress for each tracked handoff, even for projects without a Pulse. `--json` gives the same facts.
  Private, parked and archived projects stay out of the handoff list.
- [See estimated chat usage](docs/guard.md#see-estimated-chat-usage) with `sk8r cost`, for the current chat, a recorded chat (`--chat`) or recent days (`--since 7d`).
  With the guard hooks installed, sk8r projects keep local measurements for 30 days. Turn it off with `measure = "off"` under `[budget]`, and delete measurements with `sk8r cost clear`.
- Antigravity (`agy`) hook support: `sk8r context install agy` adds the `SessionStart` Pulse and handoff hook to `.agents/hooks.json` (checked by `sk8r doctor`), and `sk8r guard install agy` adds the guard and cost hooks to `~/.gemini/config/hooks.json` (with rolling backups and preserving other hooks).

### Changed

- The generated team agreement defines [wrap-up for every thread](docs/agents.md#wrap-up), including who updates the records, what test evidence to include, and how to draft the next chat's first message. The chat-length warning points to the project's wrap-up rules.
- `pack init` and `team init` create `CLAUDE.md` when requested with `--claude-md` or configured in `[agents] entry_files`. Doctor warns when a parent `CLAUDE.md` can hide the project's `AGENTS.md`.
- On a branch other than the records branch, `sk8r status` and `sk8r pulse` read the records from the records branch through Git, show how far the branch is behind, and warn when the working tree's records differ.
- The team agreement size warning uses a 4 KB limit in an entry file and 8 KB when the table lives in its own file (such as `TEAM.md`); finished tasks no longer warn about unknown or retired teammates.

### Fixed

- The pre-commit briefing hook no longer skips its refresh when Git's index only has its file stats refreshed (for example by a background `git status`).

## [1.8.0] — 2026-12-15

1.8.0: ask "What's next?" once, for all your projects.

**Updating from 1.7.1:** there is nothing to change in your projects. To let your AI answer "What's next?" in the folder above them,
[add one line to that folder's `AGENTS.md`](docs/overview.md#set-it-up).

### Added

- **[What's next across your projects](docs/overview.md).** In the folder above your projects, `sk8r status` lists each one that has a Pulse, with its next step, the
  number of open items and what's left in its `HANDOFF.md`. It only reads. `--json` gives the same facts.
- It works without settings. With a workspace map (`.workspace/workspace.toml`), you choose the order, leave out parked and archived projects, and show
  private ones by name only.
- It works in Codex on Windows, where Git refuses your projects because Codex uses its own Windows account. sk8r tells Git to trust each project while it
  reads it for this list. Your Git settings don't change. [More](docs/overview.md#reference).

### Changed

- In a place that isn't a sk8r project and has none to list, `sk8r status` says so, shows where you are and names the nearest project or workspace above.
  It no longer suggests setting up Git or sk8r there.

## [1.7.1] — 2026-12-14

1.7.1: sk8r-guard is now a life jacket, not a lock.

After a day of real use, the guard stops three accidents and lets everything else through. [Why](docs/guard.md#why).

**Updating from 1.7.0:**

- If you use the guard in Claude Code, run `sk8r guard install claude` once more. The old hook blocks every write when the guard can't run.
- If you use the chat length warning, [install its hook again](docs/briefing.md#turn-it-on-or-off) in each project. Codex then asks you to trust it again.

### Changed

- **[sk8r-guard](docs/guard.md)** stops an AI changing the team's rules, an AI writing in a project other than the one its chat was opened in,
  and an AI deleting or moving a whole project or its `.git`. Reading, unknown models, claims, records and `may_create` no longer stop anything.
- When you asked for the change, the AI says so in the open with `sk8r guard allow rules` or `sk8r guard allow <folder>`, for that chat only.
- For another project, the AI first plans the change and hands it over. A chat opened in no project, such as in the folder above your projects,
  may write that plan into a project's `HANDOFF.md`.
- There is nothing to approve. sk8r keeps the last ten versions of the rules, says when a command changed them, and `sk8r guard restore` puts one
  back. `guard = "off"` counts at once.
- If the guard can't complete its check, the write goes ahead with a warning.
- The [chat length warning](docs/briefing.md#chat-length-warning) comes at 200,000 tokens or 75% of the estimated
  compaction point, whichever comes first. You can set your own threshold. After compaction, the hook asks the
  chat to re-read the plan and log, and it can warn again.
- `sk8r context observed` scans beyond the transcript tail and reports partial results if it runs out of time.

### Added

- `sk8r status` and the chat-start hook show what's left in the project's working `HANDOFF.md`.
  For a plain handoff, they ask you to read the file. [How planning chats hand work over](docs/guard.md#a-chat-above-your-projects).
- `sk8r doctor` shows whether the optional chat length hook is missing, current or due for an update.

### Deprecated

- `sk8r guard approve`, `forget` and `check` do nothing any more and say so. 2.0 removes them.

### Removed

- The pre-commit hook no longer checks the agreement.

Tried on Windows: the guard and the chat length warning in T3 Code 0.1.16 with Claude Code and Codex. On Linux, only sk8r's own tests ran.

## [1.7.0] — 2026-12-14

1.7.0: sk8r-guard. AI writers keep to the agreement you approved.

Before Claude Code or Codex writes a file, [sk8r-guard](docs/guard.md) finds the project the file really belongs to and
checks its agreement, the model's rights and the branch's claim. It is optional, and it never checks what you do by
hand. Read [what it can and can't stop](docs/guard.md#what-it-can-and-cant-stop) before you rely on it.

### Added

- `sk8r guard approve` stores the agreement you reviewed outside your projects. AI writes stop when the agreement is
  missing, changed or not approved, also when the change was committed. `sk8r guard restore` puts the approved version
  back and keeps the changed files. Both need you at a terminal.
- `sk8r guard install claude|codex` adds one hook to that tool's user settings, after showing it. It checks file tools,
  patches and the shell commands it recognises, through links, nested projects, worktrees and workspace maps.
- `sk8r guard check --agent <model>` answers the same question for tools without a hook, and `sk8r guard status` shows
  where a project stands.
- The pre-commit hook refuses a commit from an AI session while the agreement differs from the approved one. A person
  gets a warning. Projects without an approval see no change.
- `guard = "off"` under `[agents]` turns the guard off for a project, once you approve it.

Tried with Claude Code 2.1.346 and Codex 0.177.4 on Windows, in their own tools and in T3 Code chats
([what was tried](docs/guard.md#where-it-has-been-tried)).

### Changed

- The README is shorter and starts with what sk8r does and what's new. The [docs front page](docs/README.md) is sorted by
  what you want to do.

## [1.6.0] — 2026-12-10

1.6.0: the Pulse, a plan that can span several files, and docs with one page per topic.

**sk8r 1.6.0: your project has a Pulse.**

Fresh chat? Switched models? No sweat. With sk8r, every beat stays in sync.

The [Pulse](docs/pulse.md) keeps current work, Next and one-offs at the top of the plan.
Read it with `sk8r pulse` or at the start of the generated briefing. If the Pulse points to
finished work or lacks a Next line, sk8r can stop a new step or a records commit until you fix it.

### Added

- The Pulse: a generated section at the top of the plan with In progress (from the claims, with each branch's
  state from Git), Next and one-offs. `sk8r pulse` shows it (`--json` too); `next`, `add`, `done` and `adopt`
  change it, journaled for `sk8r undo`. `sk8r status` and the briefing open with it.
- `sk8r step new` refuses to start a step while the Pulse is flatlined, and `sk8r step check` reports it.
- The pre-commit hook brings a stale In progress list up to date and refuses a records commit whose Pulse is
  flatlined. Every other hook failure stays a warning.
- Claude Code and Codex context hooks add a `SessionStart` hook that gives a fresh chat the Pulse line, and a
  warning when it is flatlined.
- The plan can span several files: `[project] plan = ["TODO.md", "todos/site.md"]`. Status, the briefing, claims,
  `brief` and `step` read them as one plan and point at tasks with `file:line`; `doctor` reports a missing file.
- `sk8r brief`, `check`, `ask` and `finish` find a task by its code, such as `sk8r brief P4` or `sk8r brief 14`.
  With several plan files a bare number is a code; with one file, a number that is a task's line keeps that
  meaning. A code shared by several tasks lists them, so you can name one as `file:line`.
- `sk8r status` warns when the briefing's generated block is out of date (`briefing-stale`).
- `sk8r --help` groups the commands: Handoff, Team, App setup and run, Utilities.
- [docs/workflow.md](docs/workflow.md): running a team of AI models with sk8r, from a fresh chat to the merge.

### Changed

- The docs moved to one page per topic: 27 pages became 15, about 15% shorter, with the guide first and the
  reference below it. Old addresses keep a one-line note pointing to the new page until 2.0.
- Status and the briefing leave out sections that have no tasks.
- Agent guide version 20 covers the Pulse; the generated team agreement adds a Pulse rule when it is enabled.

### Fixed

- A plan whose tasks sit under `## Next` or under no heading is counted, instead of showing 0/0 and an empty briefing.
- `sk8r undo` after adopting and refreshing the briefing reverses the whole setup instead of stopping halfway.
- T3 Code settings are validated as a whole before `setup`, `t3 clean` or `undo` change them; an unknown layout
  stops the change safely.
- `doctor`'s "Django database changed" fix names the right folder.
- On Windows checkouts with `core.autocrlf=true`, the pre-commit hook refreshes the briefing instead of warning
  that it has unstaged changes on every commit.
- The test suite passes on Linux systems without a `python` command and on Python 3.14.

### Upgrade notes

- Git hooks installed before 1.6.0 keep sk8r's advisory behavior until you reinstall them. Preview with
  `sk8r pack init --hook --dry-run` and apply with `sk8r pack init --hook --yes` to update the managed
  stanza. For a manual installation, see [how to update the stanza](docs/briefing.md#add-it-by-hand).
- `sk8r pack init` now adds a Pulse by default. Add `--no-pulse` to skip setup, including during a hook
  reinstall.
- The Claude Code and Codex context hook setup now includes `SessionStart` to give fresh chats the Pulse.
  Rerun [context hook setup](docs/briefing.md#turn-it-on-or-off) to add it to an existing installation.

## [1.5.0] — 2026-12-09

1.5.0: numbered presets and the sk8r mark in the terminal, with clearer first-run output and errors from a first-run review.

### Added

- `sk8r presets list` numbers each preset. Type the number wherever a preset name is asked for (`presets show`, `init --preset`, `run --preset`); files still record the name.
- In an interactive terminal, bare `sk8r` and `sk8r --version` show the sk8r mark. It never appears when output is piped, in CI, or for agents and hooks, and `NO_COLOR` turns its colour off. Built and tested on Windows only.
- `sk8r run --pack` accepts `--master` and repeatable `--model`, like `sk8r pack init`.
- Setup and run previews flag PowerShell modules installed for your user account, which `sk8r undo` leaves in place.
- `pack init`, the briefing refresh and `sk8r status` warn when top-level tasks sit outside counted sections, and name the `pack.phase_prefixes` entry that counts them.
- `sk8r doctor` warns with `records-config-missing` when `sk8r.toml` exists locally but not on the records branch.

### Changed

- `sk8r presets list` aligns names and descriptions and wraps to the terminal width.
- `status`, `team` and the briefing show plain task titles, without Markdown or leftover claim fields; the `task` values in `status` and `team` JSON use the same text.
- The briefing shows the first five warnings and `sk8r team` the first five open tasks per teammate, each followed by "and N more; see `sk8r status`". JSON still lists everything.
- `sk8r team` lists record paths one per line, `sk8r defaults` names its file first and says "not set" for empty values, and `sk8r trust` lists each resolved program once.
- Errors say what to do next: outside a Git repository, without `sk8r.toml`, for a bare `sk8r setup`, when no preset matches and when HEAD cannot be read. "Nothing written." appears once.
- `sk8r --help` opens with the two ways to start: `sk8r pack init --dry-run` and `sk8r run --dry-run`. `sk8r run --help` no longer lists the old launch arguments, and the hint for the old form keeps `--dry-run`, `--project` and `--defaults`.
- Agent guide version 19 works in T3 Code, standalone Codex and Claude Code; `--t3 off` skips T3 registration from preview to approval.
- README opens with a quick start that saves your next task and checks it with `sk8r status`, and a separate "Run this app" entry. The undo promise covers recorded changes only.

### Fixed

- Setup on a feature branch: previews name the records branch, leave the briefing refresh for that branch, and say where to commit the files. `status` and `pack` explain how to recover when `sk8r.toml` is missing from the records branch.
- `sk8r run` labels a new profile "would create", then "configuration written", instead of calling it configured.
- In a repository with no commits, `status`, `pack` and `doctor` say to review and commit the generated files, and doctor no longer warns about restore on the unborn branch.

## [1.4.3] — 2026-12-08

sk8r runs Python projects on Linux systems that only have `python3`, and Django projects start on a fresh clone: development requirements are preferred and a local SQLite database is set up with your approval.

### Fixed

- Linux commands that start with `python` fall back to `python3` when only `python3` is on `PATH`, including the static server and virtual environment setup. Plans show the selected program, and doctor explains how to install Python 3 when both names are missing.
- `status`, `step new` and `step check` tell you to move misplaced claim fields to the task's first line.
- The Django preset prefers development requirements files. On Windows, run plans and doctor warn if the selected file includes uWSGI.
- The Django preset previews and applies migrations for a confirmed local SQLite database, and gives manual setup guidance for server or unknown databases.

## [1.4.2] — 2026-12-08

Optional chat length warnings help you start a fresh chat before compaction, and a new guide explains how to use sk8r in work and client repos.

### Added

- Optional [chat length warning](docs/context-warning.md) for Claude Code and Codex, once per chat at 75% of the estimated compaction point. Preview it with `sk8r context install claude --dry-run` and see local compaction counts with `sk8r context observed`. T3 Code 0.1.14 does not display Codex hook warnings yet.
- A [guide for work and client repos](docs/work-repos.md) explains how to keep sk8r local until the team agrees to share its files.

### Changed

- The package description leads with starting a fresh AI chat and picking up from the saved project plan.
- Agent guide version 17 and the generated `AGENTS.md` block tell agents to check the team's rules first. Until the team agrees, agents must keep sk8r's files out of staging, commits and merges and leave existing `AGENTS.md` and `CLAUDE.md` files alone during sk8r setup. Run `sk8r pack init` again to refresh an existing block.

### Fixed

- The `python-server` preset binds to `127.0.0.1` by default and checks HTTP on the configured port. Use the `lan` variant to listen on all IPv4 interfaces.

## [1.4.1] — 2026-12-07

Readiness reports make problems easier to spot, and the guides clarify how to work with your AI.

### Changed

- The guide, templates and messages now say "ask your AI, then review". The checkpoint README includes a manual restore fallback.

### Fixed

- `sk8r doctor` now opens with a summary and puts blocks and warnings first. Text check reports from `doctor`, `start`, `setup`, and `run` show fix hints only for blocks and warnings.

## [1.4.0] — 2026-12-06

Local models can check their work, ask a question and record a result for the lead to review.
The new start guide and birthday walkthrough show how project files carry decisions into the next chat.

### Added

- `AGENTS.md`'s start-here block tells a model to save decisions in the project's files and not in a memory of its own, which no other model can
  read. Run `sk8r pack init` again to add it to an existing project.
- Checks written into a task, for models on your own computer (`local = true` in `[teammates]`): lines such as
  `check: results/berries.csv rows 5` under a task, tested by `sk8r check <task>` and shown in `sk8r brief`. There are
  kinds for any file (`exists`, `header`), tables (`rows`, `filled`, `decimals`, `dates`, `one-of`, `sorted`, `unique`,
  `same-as`), texts (`mentions`, `without`, `max-words`) and the form of JSON, TOML and Python files (`valid`). They
  are read from the committed plan, and nothing is run. Guide: `docs/checks.md`.
- Questions from models on your own computer: `sk8r ask <task> "..."` saves one in `.team/questions/`, `sk8r status` shows it, and
  `sk8r answer` adds the answer with its source, a committed file or the owner. `sk8r brief` tells a local model how to ask and
  starts the next session with the answers. Guide: `docs/questions.md`; agent guide version 14.
- The last command of a model on your own computer: `sk8r finish <task> "..."` runs the task's checks, refuses with one clear next step,
  or adds an entry to the model's own log in `.team/logs/` (`log` in its `[teammates]` table) and tells it to stop. Its message from
  `sk8r brief` has no Git steps any more; the lead commits the result. `sk8r status` lists tasks that are reported as done and those given out without
  a result. Guide: `docs/finish.md`; agent guide version 16.
- Folders outside the project and verified checkpoints: `[folders.<name>]`
  with a known base or an absolute path, patterns and a size limit, overridable per machine in
  `defaults.toml`; `[checkpoints] dir`; `sk8r checkpoint save`, `list`, `verify` and `guard`. The
  backup gate: `guard` exits 0 only when a reliable checkpoint covers every declared folder and the
  live files still match it; `sk8r status` shows `Protection:`, doctor reports `backup-missing`,
  `backup-stale`, `backup-ready`, `folder-missing` and `checkpoints-invalid`, and the briefing lists
  the declared folders.
- `sk8r checkpoint switch LABEL` makes the declared folders match a checkpoint: it verifies the
  target, backs up and verifies the current state first, refuses while a file is in use, and puts
  the previous state back if anything fails. Hard-linked files, as mod managers deploy them, are
  refused unless `--allow-hard-links`.
- `sk8r share` previews and creates a local, scrubbed export of the text files in `[share] include`.
  It refuses likely secrets, links, private folders and existing destinations, and writes a README
  summarizing replacements.
  For JSON files, it checks decoded strings and preserves the surrounding formatting.
- `sk8r pack init` asks for the project's one master model and then for its other models, from a list
  of common ones or a name you type, such as a local model's. `--master NAME` and `--model NAME` answer
  without a terminal. They are saved as `[agents] lead` and `[teammates]` and named in `AGENTS.md`;
  doctor reports `master-stale` when the two differ. Agent guide version 13 asks the same questions.
- `sk8r pack init` creates or extends `CLAUDE.md` to import `AGENTS.md`. Without it, Claude Code skipped
  sk8r's instructions in a project that already had a `CLAUDE.md`.
- Running `sk8r pack init` again in a general project keeps its general instructions without `--general`,
  and updates an outdated team agreement.
- A walkthrough for projects that aren't code, `docs/general-projects.md`, with a worked example, and
  a step for them in the agent guide (version 12).

### Changed

- Local reports, questions and briefs are tied to one job. The committed task title, model, notes and allowed paths
  identify the job. Status uses their recorded order and keeps a task waiting while it has an open question.
- The local model's brief gives it one command to finish or one command to ask for missing information. The lead reviews
  the files and commits them with the model's work log. See [the local-model guide](docs/agents.md#give-a-small-task-to-a-local-model).
- The [start guide](docs/start.md), [birthday walkthrough](docs/first-try.md), [word list](docs/words.md) and
  [command reference](docs/reference.md) cover the first setup, the daily routine and command options.
- `sk8r pack init` gives a notes-only project a starter task for its next action. It includes a backup task when the project
  declares outside folders. `sk8r pack init --help` and `sk8r team refresh --help` explain their own actions.
- The package lists Windows and Linux as the supported platforms. Automated macOS tests continue while hands-on testing is pending.

### Fixed

- `sk8r pack init`, `pack`, `team init` and `team refresh` refuse to change a hard-linked file instead of
  separating its two names, which `sk8r undo` could not restore. At the end of `pack init`, a hard-linked pack that is
  out of date is left alone, with a message.
- `pack init --json` and `team init --json` never ask in a terminal, so their output is always valid JSON.
- `pack init` explains settings it cannot add to, such as `agents = { lead = "x" }`, instead of failing
  with a duplicate-table error or a traceback, and accepts an indented `[agents]`.
- `CLAUDE.md` files in other folders import the agreement by its path from there, and paths with spaces work.
- Markers inside a Markdown example are no longer taken for sk8r's own blocks, and nothing is added after
  a code block that is never closed. When it is not clear where an example ends, sk8r refuses.
- Blocks added to instruction files with Windows line endings use them too.
- Doctor reports `entry-file-missing` when `CLAUDE.md` only mentions the agreement in an example or a
  comment, or when its sk8r block is incomplete.
- `sk8r pack init` checks that it can save undo history in Git's private folder before writing the project files.
  A read-only Git folder gives a message with the next step instead of leaving part of the setup behind.
- sk8r checks its private Git paths before reading or writing the undo journal, setup records and start-check logs.
  A symbolic link or Windows junction in those paths stops the operation.
- `sk8r finish` protects the lead's records and saves the hashes of the files it actually checked. It checks compared files
  again before saving the report. Tasks without checks need evidence of a new or changed result since the first brief.
- Concurrent `ask`, `answer` and `finish` calls wait for one writer at a time. Invalid question files, unsafe result paths
  and conflicting job records produce a refusal or warning.
- Questions from different branches can be renumbered without hiding each other. A deleted committed question no longer
  brings an older report back as current. Oversized numbers in question files and work logs are reported as damaged records.
- `sk8r status` warns when plan headings leave all tasks uncounted, or when a reported result's `same-as` comparison fails
  against the current source file.
- `sk8r undo` prints what it reversed and what it left. It keeps changed or older non-empty setup folders and keeps older
  changes that overlap a skipped change.

## [1.3.0] — 2026-11-28

A preset for PowerShell 7 desktop apps.

### Added

- The `powershell-gui` preset: a PowerShell 7 desktop app (WinForms or WPF) with a `dev` profile
  that runs its script and a `check` profile with Pester and PSScriptAnalyzer tabs; setup installs
  the check tools and, from `RequiredResources.psd1`, the app's modules through PSResourceGet.

## [1.2.0] — 2026-11-20

Projects that aren't code: the same briefing, plan and log for a game setup, a writing
project or a home lab, with backup-first rules for every session.

### Added

- `sk8r pack init --general`: the light setup for a project that is not code. A briefing from a general
  template, a plan and a dated log, with no run kit; `[project]`
  gains `kind = "general"` and `log`. Doctor leaves out the run kit for such a project
  (`project-general`, `log-missing`, `general-run-profiles`), and `sk8r run` refuses it.

## [1.1.0] — 2026-11-19

The agents kit: run a team of AI agents with a registry, a generated agreement, task briefs and
a step helper. See [running a team of AI agents](docs/agents.md).

### Added

- The teammate registry: an `[agents]` table in `sk8r.toml` names the lead,
  the agreement and entry files, the records, what nobody may commit and the checks to show;
  teammates gain `role`, `strengths`, `delivery`, `email`, `trailer`, `may_create` and `active`.
  Tasks may carry their own `may_create` patterns. Files using these keys need this version.
- `sk8r team` shows the registry with each teammate's open tasks, read like `sk8r status`.
- `sk8r step new <branch> --from <base>` starts a claimed step: it checks the committed claim, a
  clean checkout and the base, shows the plan, asks once, then creates the branch and switches to it.
  It never writes the claim, merges or stashes; `--create-base` starts a new phase branch.
- `sk8r brief <task>` prints a task's brief filled from the records; missing facts are marked
  `<to fill: ...>` and warned about, never guessed. The plan reader keeps each task's note lines.
- `sk8r step check <branch> --from <base>` reviews a step branch's own commits: files created
  outside permissions or matching `never_create`, records changed off the records branch, and
  missing `Co-Authored-By` trailers.
- `sk8r team init` adds `[agents]`, a generated team agreement in `AGENTS.md` and a `CLAUDE.md`
  pointer after one approval, journalled for `sk8r undo`; `sk8r team refresh [--check]` keeps the
  agreement current. Doctor adds `agents-block-stale` and `entry-file-missing`.
- `docs/agents.md`: running a team of AI agents with sk8r, from setup to the loop for one step.
- Plan warnings `assignee-inactive` and `may-create-invalid`; with `[agents]`, doctor's
  `agents-lead-missing` and `claim-branch-missing`. `sk8r status` reports a disagreeing `[agents]`
  table as it does for teammates.

### Changed

- The agent guide is version 11: a seventh step offers the agents kit, and a new rule leaves claims
  and the registry to the lead.

## [1.0.2] — 2026-11-19

Fixes found by the first real project to adopt sk8r.

### Fixed

- T3 button ids follow T3's rule (1 to 24 of `a-z`, `0-9`, `-`): a long id keeps its start and
  ends in a short hash. Previously a variant's check button could exceed 24 characters, and T3
  refused the whole set.
- A profile that doctor blocks no longer stops every other profile's T3 buttons: it is left out
  with a warning, and doctor's `t3.json` check agrees.
- Editing tool settings in `pyproject.toml` no longer asks for setup: the uv and Poetry setups in
  the presets watch only their lock file. Existing `sk8r.toml` files keep their inputs until edited.
- Django presets no longer write generic settings the app may not read: the settings file sits
  beside `manage.py`, defaults fill only keys the project's example file lists, and there is no
  SQLite `DATABASE_URL` default. `sk8r setup` and `sk8r run` name the file before writing.

### Changed

- `sk8r run --t3 auto` is the new default: buttons go straight into T3's settings when the T3
  project is known, and into `t3.json` otherwise. T3 has no import for `t3.json`, so the
  instructions to import it are gone.
- sk8r remembers a repository's T3 project id after the first `--t3-project`, so later runs need
  none; worktrees share it.
- Backups of T3's settings go into sk8r's own folder and only the newest 3 are kept; nothing is
  written beside T3's settings file any more.
- Your T3 project defaults (model, thread mode) are written into a project only with
  `--t3-defaults`.
- `sk8r trust` and the approval prompt name what changed (`added:` and `removed:` lines) last,
  right above the question, and doctor's `trust-changed` names up to three changes instead of
  only counting them.
- `sk8r run` no longer offers `sk8r pack init` to a project that already has a context pack.
- Agent guide version 10.

### Added

- `[pack] max_task_chars` cuts long task titles in the context pack with an ellipsis, keeping
  each `file:line` reference (0, the default, keeps them whole).
- **Project presets:** a repository's own `.sk8r/presets/<name>.toml` is found before sk8r's
  presets by `--preset`, `sk8r presets` and `sk8r run`'s detection, and wins when it matches.
  Doctor's `preset-drift` warns when a profile added from it no longer matches the preset;
  `sk8r init --preset <name> --replace <profile>` updates the profile after showing the diff.
- Detect paths can list alternatives (`a | b`) and use `*` in one folder; `django-expo` now
  detects an Expo app inside a workspace (`frontend/apps/*/app.*`).
- `sk8r t3 clean` removes sk8r buttons left in T3's settings (repository gone, id replaced, or
  a project you name) and old sk8r backups beside T3's settings, after showing them and asking.
  Doctor reports them as `t3-leftovers`.

## [1.0.1] — 2026-11-16

### Fixed

- The project page on PyPI shows the logo and working links: the README now uses absolute URLs,
  since PyPI cannot resolve paths relative to the repository.

## [1.0.0] — 2026-11-16

The first release on PyPI (`uv tool install sk8r`), rehearsed as 1.0.0rc1 on TestPyPI.

### Added

- **Repository trust** (`sk8r trust`): sk8r runs a project's declared commands only after you
  approve them once on your machine; any change to them asks again and shows what changed.
  Approvals live outside the repository. `sk8r run`'s plan includes the commands when they are
  new or changed; configuration sk8r writes itself is approved automatically. Doctor reports the
  trust state, and the agent guide (version 7) tells assistants to show the commands in full.

### Changed

- `sk8r status`, `sk8r pack` and doctor work in projects that never adopted the context pack:
  status says there is no task list and suggests `sk8r pack init` instead of failing.
- When `sk8r.toml` sets no records branch, sk8r uses `main`, then `master`, then the checked-out
  branch, so status, pack and the commit hook work in `master` repositories.
- `sk8r pack init` also finds task lists in `plan/` and `docs/`.
- The `django` preset serves on localhost by default; a `lan` variant serves on the local network.
- Setup separates required from optional app settings and shortens long lists.
- Run buttons appear in T3 on their own; Ctrl+R is only a fallback (agent guide version 8).
- The start check only connects to this machine (`localhost`, `127.0.0.0/8`, `[::1]`); other
  `check_url` hosts are configuration errors and external preview URLs are never fetched.

## [0.1.0] — 2026-11-15

The first public version.

### Added

- **One-approval setup** (`sk8r run`): identify the project from presets, infer choices from its
  files, write `sk8r.toml`, install dependencies, fill missing local-development settings, add run
  buttons to T3 Code, and verify that servers start, all after a single yes.
- **Launching** (`sk8r start`): one terminal tab per process in Windows Terminal, tmux or
  Terminal.app, or printed commands; `--tab <t> --here` runs one tab in the current terminal.
  Plans name the full path of every program, found only in the absolute folders on `PATH`.
- **Presets**: `django`, `django-vite`, `django-expo`, `fastapi-vite`, `node-next`, `python-server`,
  with Python choices `venv`, `uv`, `poetry` and `plain`, and Node choices `pnpm`, `npm` and `yarn`.
- **Setup** (`sk8r setup`): declared, confirmed, recorded with input hashes, independent entries.
- **App settings**: missing or empty `.env` keys filled with local-development defaults; values are
  never printed or overwritten.
- **Start check** (`sk8r verify`): background launch, real HTTP answer, own process tree stopped,
  busy ports refused.
- **Readiness check** (`sk8r doctor`): read-only findings with stable codes and fixes, `--json`.
- **Undo** (`sk8r undo`): every write journalled and reversible, including editor buttons.
- **Agent guide** (`sk8r guide`): versioned instructions for AI assistants.
- **Project status and briefing** (`sk8r status`, `sk8r pack`), an optional advisory commit hook,
  and an optional Claude Code reminder.
- **Context-pack adoption** (`sk8r pack init`): one approved, undoable plan creates the briefing
  from a template, finds `TODO.md` or `todo.md` (keeping its exact spelling) or creates a starter
  list, records the plan, pack and records branch in `sk8r.toml`, adds a start-here block to
  `AGENTS.md`, and fills the generated block. `--hook` integrates the pre-commit refresh (existing
  hooks extended, `core.hooksPath` respected); `--remind claude` merges the Claude Code reminder.
  `sk8r run --pack` and the `[pack] adopt` default offer it in the one-approval plan.
