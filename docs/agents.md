# Several AI models on one project

Open a new chat in the same project to switch models. In T3 Code, choose **New thread** and pick the model.
One **master**, called the **lead** in settings, looks after the plan and reviews work.
Try [the birthday example](first-try.md) first.

For the full routine from planning through review and wrap-up, see [How to run a team of AI models with sk8r](workflow.md).

## Give a small task to a local model

1. Ask the master to name the files the task should produce and write [checks](checks.md) for them. For a table, start with its column headings.
2. Give the local model the message from `sk8r brief`. It gets the task, the files it can write and the checks to run.
3. If it needs a fact, it [saves a question](questions.md). You or the master answer, then start a fresh chat with a new brief.
4. When it has a result, it [runs the checks and files a report](finish.md). The master reads the result and decides whether to accept it.

Local models are the ones you run on your computer. Tell your lead to register one with `local = true` and set its
`may_create` paths as shown in [the checks guide](checks.md#set-it-up-once).

## The idea

The lead edits the records on the records branch, usually `main`. Each claimed step has one model and its own
branch. See [Git terms](words.md) and [what counts as a record](#team-the-registry-and-sk8r-team).

## Set it up

1. Tell your lead AI who is on the team and review the tables it adds to `sk8r.toml`. Use the identifiers your tools report:

   ```toml
   [teammates.claude-opus-5-5]
   display_name = "Claude Opus 5.5"
   maker = "Anthropic"
   role = "Lead: plans, reviews and merges"
   email = "noreply@anthropic.com"

   [teammates.gpt-6-2-sol]
   display_name = "GPT-6.2 Sol"
   model = "gpt-6.2-sol"
   maker = "OpenAI"
   role = "Builder"
   email = "noreply@openai.com"
   may_create = ["src/**", "tests/**"]
   ```

   `sk8r pack init` can write these tables. It asks for the master (the lead) and the other models. Tell the lead
   what roles and `may_create` paths to add.

2. Preview and adopt the kit in one approved step:

   ```text
   sk8r team init --lead claude-opus-5-5 --dry-run
   sk8r team init --lead claude-opus-5-5 --yes
   ```

   This adds an `[agents]` table and writes a generated team agreement into `AGENTS.md`, keeping your own text.
   Add `--claude-md` to both commands if you need a `CLAUDE.md` pointer for older Claude Code versions.
   `sk8r undo` reverses the changes.

3. Tell the lead what to add to `[agents]`. Set `checks` for project commands shown in briefs for models that commit,
   `never_create` for files nobody commits, and `records` for extra files only the lead changes. Ask it to use
   `check:` lines in `TODO.md` for local-model results. Review the changes before the lead commits. Run
   `sk8r team refresh` to keep the agreement in step. In CI, `sk8r team refresh --check` fails when it is stale.

`sk8r team` shows the result: the lead, each teammate's role, permissions, trailer and open tasks.

## The loop for one step

For a local model, the lead gives out the task by its plan line, such as `TODO.md:12`. Use this branch
workflow for a model that makes its own commits.

1. **Claim** (the lead, on `main`): add `` · `assigned_to: gpt-6.2-sol` · `branch: phase-2-api` `` to the
   task, optionally `` · `may_create: docs/api/**` `` for this task only, and commit. The middle dot separates fields.
2. **Start** the step: `sk8r step new phase-2-api --from phase-2-backend` checks the committed claim,
   a clean checkout, the base and the [Pulse](pulse.md#when-sk8r-stops-you), shows the plan and asks
   once. `--create-base` starts a new phase branch from `main`.
3. **Brief** the builder: `sk8r brief phase-2-api --from phase-2-backend` prints the brief to paste
   as its first message. Anything missing is marked `<to fill: ...>`, never guessed.
4. **Build**: the builder works only on its branch, commits with its `Co-Authored-By` trailer and
   sends a `[HANDOFF]` message when done. For a [local model](#give-a-small-task-to-a-local-model), the lead commits
   the result and log with the model's `Co-Authored-By` line.
5. **Review**: `sk8r step check phase-2-api --from phase-2-backend` lists files created outside the
   builder's permissions, files nobody may commit, records changed off `main` and commits without
   the builder's trailer. It also reports a flatlined Pulse. Work merged in from `main` is excluded
   from the builder's review.
6. **Merge and close** (the lead): merge the step into the phase branch with `--no-ff`, then tick the
   task and remove its `branch` field on `main`. If the Pulse is enabled, update Next with
   `sk8r pulse next "<text>"` as part of closing the task. `sk8r step check` says `already-merged`
   when the branch is in. Doctor warns about claims whose branch does not exist.

## Checks that keep it honest

- `sk8r status` and `sk8r team` read the records branch's committed plan and registry from any
  other branch, so a step branch cannot widen its own permissions.
- Doctor, with `[agents]`: `agents-lead-missing`, `claim-branch-missing`, `agents-block-stale`,
  `entry-file-missing`.
- Plan warnings: `unknown-teammate`, `assignee-inactive`, `duplicate-branch`, `may-create-invalid`,
  `check-invalid`, `check-ignored`.

Tell the lead to mark former teammates with `active = false`. Old tasks still resolve, and new assignments to them
are flagged.

For the settings and command options, see [Reference](#reference).

## Reference

### Team: the registry and `sk8r team`

The registry is optional.

```toml
[agents]
lead = "claude-opus-5-5"              # a teammate identifier: owns the records, reviews and merges
agreement = "AGENTS.md"               # default
entry_files = ["CLAUDE.md"]           # optional, defaults to []
log = "log.md"                        # optional
records = ["README.md", "research/**"]
never_create = [".env", "**/*.pem"]   # nobody commits these
checks = ["uv run ruff check", "uv run python -m unittest discover -s tests"]

[teammates.gpt-6-1-sol]
display_name = "GPT-6.1 Sol"
model = "gpt-6.1-sol"                 # the identifier; without it, the key is
maker = "OpenAI"
role = "Builder"
strengths = ["backend", "tests"]
delivery = "Codex task thread, medium reasoning"
email = "noreply@openai.com"
trailer = "GPT-6.1 Sol (gpt-6.1-sol) <noreply@openai.com>"  # optional exact form
may_create = ["src/**", "tests/**"]
active = true                         # false keeps a former teammate for history
local = false                         # true for a model on your own computer: checks, questions, sk8r finish
log = "builder-sol.md"                # its own log in .team/logs/; default: builder-<key>.md
```

- **Identifiers.** A teammate's identifier is its `model` when set, otherwise its key; plan
  assignees (`assigned_to`) use the same names. Identifiers must be unique, and `lead` must name an
  active teammate.
- **Records** are the lead's files, changed only on the records branch: the plan, the pack and its
  rules, the agreement, the entry files, the log, `sk8r.toml`'s `[agents]` and `[teammates]`
  tables, and whatever `records` adds.
- **Creating files** has three levels: a teammate may create what its `may_create` patterns match
  (plus a task's own `may_create` field); anything else it asks the lead for; nobody commits what
  `never_create` matches. The lead may create anything except `never_create`. These are an agreement
  that later steps check at review, not a sandbox. [sk8r-guard](guard.md)
  doesn't check them either; it only prevents accidents, such as an AI changing the wrong project.
- **Patterns** are repository-relative with forward slashes: `*` and `?` stay within one folder,
  `**` as a whole segment spans folders (`src/**`, `**/*.pem`); matching is case-sensitive on every
  platform.
- **A task's own permission:** `` - [ ] tests · `assigned_to: gpt-6.1-sol` · `may_create: e2e/**, docs/e2e.md` ``
  adds those patterns for that task only.
- **`checks`** are shown to people and agents; sk8r never runs them.
- **The trailer** for a teammate's commits is `Co-Authored-By: <trailer>`, by default
  `<display_name> (<identifier>) <email>`.

`sk8r team` lists the lead, records, `never_create`, checks, teammate roles, strengths, delivery, permissions,
trailers and open tasks with branches. It includes unknown assignees and the unassigned open count.
It reads [committed records](briefing.md#project-status) off the records branch and never writes. Text shows the
total and first five open tasks per teammate. `--json` returns `team_version: 1` and all open tasks.

#### The agreement: `sk8r team init` and `sk8r team refresh`

```text
sk8r team init --lead claude-opus-5-5 --dry-run   # the plan
sk8r team init --lead claude-opus-5-5 --yes       # after reviewing it
sk8r team refresh                                 # after changing [agents] or [teammates]
sk8r team refresh --check                         # in CI: exit 3 when stale
```

`sk8r team init` shows one plan and, after one approval, adopts the kit:

- adds an `[agents]` table to `sk8r.toml` when there is none (`--lead` sets its lead to an existing
  teammate; teammates are never invented, and a configured lead is kept);
- writes the **team agreement** into the agreement file (`AGENTS.md`) between
  `<!-- sk8r:agents:start -->` and `<!-- sk8r:agents:end -->`: right after `pack init`'s start-here
  block when there is one, otherwise at the end, creating the file when needed;
- adds a short block between `<!-- sk8r:entry -->` and `<!-- /sk8r:entry -->` to each configured entry file.
  `CLAUDE.md` imports the agreement (normally with `@AGENTS.md`). Other entry files get a
  "Read AGENTS.md first" line.

Entry files default to an empty list. Use `sk8r team init --claude-md` for older Claude Code versions
or list `CLAUDE.md` in `[agents] entry_files` to create it. When you set `entry_files`, `team init`
uses that list. An explicit empty list leaves `CLAUDE.md` alone unless you pass `--claude-md`.
When `team init` updates an existing pointer, it keeps the handwritten content.

Claude Code reads `AGENTS.md` when there is no `CLAUDE.md` in the project folder or above it.
A parent `CLAUDE.md` can hide the rules from a project that has only `AGENTS.md`. `sk8r doctor`
warns with the parent file's path and suggests adding `@AGENTS.md` there or removing it.

The generated agreement lists active teammates, former teammates, the lead, records, record branch,
permissions, claims, steps, merges, message subjects, trailer rule, checks and tools. It includes no dates
or hashes. Only marked blocks change. Both commands emit `agents-block-large` when the block
exceeds 4,000 bytes in an entry file such as `AGENTS.md`, or 8,000 bytes in a standalone agreement
file such as `TEAM.md`.

`sk8r team refresh` regenerates the block on the records branch (elsewhere it skips and exits 0);
`--check` writes nothing and exits 3 when the block is stale. `team init` and `team refresh`
journal every write, so `sk8r undo` steps back through refreshes to the files as they were before
`team init`, leaving files you edited since alone. With `[agents]`, doctor warns
`agents-block-stale` (on the records branch, a missing or outdated block) and `entry-file-missing`.

#### Wrap up

Say “wrap up” in any team thread, at any chat length. Builders and managers propose record edits.
The lead writes them, or grants temporary lead authority with your consent. The agreement asks the AI to:

1. Commit its work under the team's rules or list exactly what remains uncommitted.
2. Update links to the work and handoff, and propose updates to links in records the AI cannot edit.
3. Apply those record rules to task-list updates.
4. Prepare a change note for the lead's log with the date, changes, commit, commands run, platforms,
   results, checks still unrun, and open questions.
5. Draft the first message for your next chat using relevant log headings and topics you raised.
   The message asks how much context you want before the new chat loads details.

If there are no project wrap-up rules, the chat-length warning asks the AI to save the state,
decisions and next step in the plan and log, then provide the next chat's first message.

#### Starting a step: `sk8r step new`

```text
sk8r step new phase-2-api --from phase-2-backend --dry-run
sk8r step new phase-2-api --from phase-2-backend            # asks once
sk8r step new phase-2-api --from phase-2-backend --create-base --dry-run
```

`step new` reads committed settings and [claims](#the-loop-for-one-step), even on the records branch.
`status`, `step new` and `step check` flag claim fields on continuation lines. Example:
`` - [ ] Build the API · `assigned_to: gpt-6.2-sol` · `branch: phase-2-api` ``.
The first failed check returns `refused [<code>]` without changes:

1. The records branch's committed `sk8r.toml` and plan can be read (`records-unreadable`); the
   names are valid branch names (`invalid-name`) and differ (`same-branch`).
2. No merge, rebase, cherry-pick, revert or bisect is in progress (`operation-in-progress`).
3. No staged, unstaged or conflicted changes (`uncommitted-changes`). Untracked files are listed and
   allowed.
4. When enabled, the committed [Pulse](pulse.md#when-sk8r-stops-you) passes the check. A flatlined
   Pulse is refused (`pulse-flatlined`). A skipped beat adds a note to run `sk8r pack` on the records branch.
5. An open task claims the branch (`no-claim`) with an assignee (`claim-unassigned`); tasks sharing it
   have the same assignee (`claim-conflict`); with teammates configured the assignee is known
   (`assignee-unknown`) and active (`assignee-inactive`).
6. The branch does not exist yet (`branch-exists`; resume with `git switch`). A remote branch of the
   same name is noted.
7. `--from` names an existing local branch; a missing one is refused with close names
   (`base-missing`), unless `--create-base` creates it at the records branch's tip.

The plan lists the task, assignee, base commit, whether the base is behind the records branch, open branch
locks and Git commands. Noninteractive use requires `--yes`. It runs `git branch <base> <commit>` with
`--create-base`, then `git switch -c <branch> <base>`. It prints how to go back. `--json` returns the plan
or refusal with `step_version: 1`. Exit 0 for success or preview, 1 for refusal, cancellation or failure,
2 for usage errors.

#### A task's brief: `sk8r brief`

```text
sk8r brief phase-2-api --from phase-2-backend   # by the branch a task claims
sk8r brief P4                                        # or by the task's code (14, P4, M1)
sk8r brief TODO.md:209                               # or by line
sk8r brief P4 --json                                 # facts, warnings and text for an agent
```

A bare number or code such as `14` or `P4` finds the task that starts with that code. With one plan file, a
number that is the line of a task still means that line; with several, name a line as `<file>:<line>`. If two
open tasks share a code, sk8r lists them and asks for `<file>:<line>`.

`sk8r brief` prints a fixed brief for one task, to paste as a builder's first message: who they
are, the task and its phase, the lead, what to read first, the branch and its base, the scope (the
task's title and its indented note lines), where they may create files (their own `may_create` plus
the task's), what nobody commits, the records, the checks to run, what "done" means, the pause rule,
the handoff message and their commit trailer. Every fact comes from the records branch's committed
plan and `sk8r.toml`; a fact that is missing is printed as `<to fill: ...>` and named on standard
error (`no-claim`, `no-base`, `no-agents`, `no-checks`, `no-lead`, `no-email`, ...), never guessed.
The base is not recorded anywhere, so name it with `--from`. No file of the project is changed.

For an open task of a teammate with `local = true`, the message is a shorter one, without branch, commits, trailer and handoff. It ends with
[`sk8r finish`](finish.md#a-local-models-last-command-sk8r-finish), and the time is noted in Git's own folder for `sk8r status`.

#### Reviewing a step: `sk8r step check`

```text
sk8r step check phase-2-api --from phase-2-backend
```

A read-only review aid for the lead. For file and commit checks it looks at the branch's own work,
the non-merge commits on the branch that are in neither the base nor the records branch. It reports:

- `create-not-permitted`: a file added outside the assignee's and the task's `may_create` (never for
  the lead);
- `create-forbidden`: a file added that matches `never_create`;
- `record-changed`: a record changed on the branch, including `sk8r.toml`'s `[agents]` or
  `[teammates]`;
- `trailer-missing`: a commit whose `Co-Authored-By` lines name neither the assignee's identifier,
  its display name nor its exact `trailer`;
- `pulse-flatlined`: the [Pulse on the records branch](pulse.md#when-sk8r-stops-you) needs repair.

It also says `no-commits-yet` for a branch still at its base's tip, `already-merged` when the branch
is fully merged into its base (tick the task and remove its lock), and `permissions-not-configured`
without an `[agents]` table. sk8r never runs the project's checks. `--json` prints the result with
`step_version: 1`. Exit 0 when there are no findings, 1 with findings or when refused (a missing
branch, base or claim), 2 on usage errors.

Plan warnings gain `assignee-inactive` (an open task assigned to an inactive teammate) and
`may-create-invalid` (a task's `may_create` pattern that is not valid). With an `[agents]` table,
doctor adds `agents-lead-missing` (no lead) and `claim-branch-missing` (an open task's `branch`
names no local branch).
