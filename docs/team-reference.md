# Team and branch reference

## Team: the registry and `sk8r team`

The agents kit records who works on a project and what each teammate may
do. Everything is optional: a project without an `[agents]` table works as before.

```toml
[agents]
lead = "claude-opus-5-5"              # a teammate identifier: owns the records, reviews and merges
agreement = "AGENTS.md"               # default
entry_files = ["CLAUDE.md"]           # default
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
  that later steps check at review, not a sandbox.
- **Patterns** are repository-relative with forward slashes: `*` and `?` stay within one folder,
  `**` as a whole segment spans folders (`src/**`, `**/*.pem`); matching is case-sensitive on every
  platform.
- **A task's own permission:** `` - [ ] tests · `assigned_to: gpt-6.1-sol` · `may_create: e2e/**, docs/e2e.md` ``
  adds those patterns for that task only.
- **`checks`** are shown to people and agents; sk8r never runs them.
- **The trailer** for a teammate's commits is `Co-Authored-By: <trailer>`, by default
  `<display_name> (<identifier>) <email>`.

`sk8r team` shows the lead, records, `never_create` and checks, then each teammate with its role,
strengths, delivery, what it may create, its trailer and its open tasks with their branches. It
also lists assignees missing from the registry and the number of unassigned open tasks. Like
`sk8r status`, off the records branch it reads the records branch's committed `sk8r.toml` and plan,
so editing the registry on a step branch changes nothing (and `status` reports the disagreement).
The text shows the total and the first five open tasks per teammate. `--json` prints one object
with `team_version: 1` and all open tasks. It never writes.

### The agreement: `sk8r team init` and `sk8r team refresh`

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
- adds a short block between `<!-- sk8r:entry -->` and `<!-- /sk8r:entry -->` to each entry file:
  `CLAUDE.md` imports the agreement with `@AGENTS.md` (Claude Code's import); other names get a
  "Read AGENTS.md first" line. Codex reads `AGENTS.md` itself, so it needs no entry file.

The agreement is generated from the registry: the lead, a table of active teammates (identifier,
name, role, what each may create), former teammates, the records and the branch they change on,
the three levels for creating files, claims and branch locks, steps and merges, the message
subjects, the commit trailer rule, the checks and the tools. It holds no dates or commit hashes, so
it changes only when the registry or the records change. Content outside the markers is never
touched, existing files are never overwritten, and a block over 4,000 bytes is written with an
`agents-block-large` warning (the file is read at the start of every session).

`sk8r team refresh` regenerates the block on the records branch (elsewhere it skips and exits 0);
`--check` writes nothing and exits 3 when the block is stale. `team init` and `team refresh`
journal every write, so `sk8r undo` steps back through refreshes to the files as they were before
`team init`, leaving files you edited since alone. With `[agents]`, doctor warns
`agents-block-stale` (on the records branch, a missing or outdated block) and `entry-file-missing`.

### Starting a step: `sk8r step new`

```text
sk8r step new phase-2-api --from phase-2-backend --dry-run
sk8r step new phase-2-api --from phase-2-backend            # asks once
sk8r step new phase-2-api --from phase-2-backend --create-base --dry-run
```

A step starts from a **claim**: an open task carrying `assigned_to` and `branch` in the trailer on its
first line, committed on the records branch. For example, `- [ ] Build the API ·` followed on the
same line by `` `assigned_to: gpt-6.2-sol` · `branch: phase-2-api` ``. `status`, `step new` and
`step check` point to claim fields on continuation lines so you can move them to the first line.
sk8r never writes the claim; the lead records it. `step new` reads the committed
plan and settings even on the records branch, so an uncommitted claim does not count. It checks,
in order, and refuses with nothing changed at the first failure (`refused [<code>]`):

1. The records branch's committed `sk8r.toml` and plan can be read (`records-unreadable`); the
   names are valid branch names (`invalid-name`) and differ (`same-branch`).
2. No merge, rebase, cherry-pick, revert or bisect is in progress (`operation-in-progress`).
3. No staged, unstaged or conflicted changes (`uncommitted-changes`). Untracked files are listed and
   allowed.
4. An open task claims the branch (`no-claim`) with an assignee (`claim-unassigned`); tasks sharing it
   have the same assignee (`claim-conflict`); with teammates configured the assignee is known
   (`assignee-unknown`) and active (`assignee-inactive`).
5. The branch does not exist yet (`branch-exists`; resume with `git switch`). A remote branch of the
   same name is noted.
6. `--from` names an existing local branch; a missing one is refused with close names
   (`base-missing`), unless `--create-base` creates it at the records branch's tip.

The plan shows the task, the assignee, the base and its commit, a note when the base is behind the
records branch (merge the records branch in after switching; sk8r does not merge), the other open
steps holding branches (one checkout has one active task writer) and the Git commands. Without a
terminal it needs `--yes`. It runs `git branch <base> <commit>` (only with `--create-base`) and
`git switch -c <branch> <base>`, writes no files, and prints how to go back. `--json` prints the
plan or the refusal with `step_version: 1`. Exit 0 when done or for a dry run, 1 when refused,
cancelled or failed, 2 on usage errors.

### A task's brief: `sk8r brief`

```text
sk8r brief phase-2-api --from phase-2-backend   # by the branch a task claims
sk8r brief TODO.md:209                               # or by line
sk8r brief 209 --json                                # facts, warnings and text for an agent
```

`sk8r brief` prints a fixed brief for one task, to paste as a builder's first message: who they
are, the task and its phase, the lead, what to read first, the branch and its base, the scope (the
task's title and its indented note lines), where they may create files (their own `may_create` plus
the task's), what nobody commits, the records, the checks to run, what "done" means, the pause rule,
the handoff message and their commit trailer. Every fact comes from the records branch's committed
plan and `sk8r.toml`; a fact that is missing is printed as `<to fill: ...>` and named on standard
error (`no-claim`, `no-base`, `no-agents`, `no-checks`, `no-lead`, `no-email`, ...), never guessed.
The base is not recorded anywhere, so name it with `--from`. No file of the project is changed.

For an open task of a teammate with `local = true`, the message is a shorter one, without branch, commits, trailer and handoff. It ends with
[`sk8r finish`](local-reference.md#a-local-models-last-command-sk8r-finish), and the time is noted in Git's own folder for `sk8r status`.

### Reviewing a step: `sk8r step check`

```text
sk8r step check phase-2-api --from phase-2-backend
```

A read-only review aid for the lead. It looks only at the branch's own work: non-merge commits on
the branch that are in neither the base nor the records branch, so work that arrived by merging the
records branch in is not the builder's. It reports:

- `create-not-permitted`: a file added outside the assignee's and the task's `may_create` (never for
  the lead);
- `create-forbidden`: a file added that matches `never_create`;
- `record-changed`: a record changed on the branch, including `sk8r.toml`'s `[agents]` or
  `[teammates]`;
- `trailer-missing`: a commit whose `Co-Authored-By` lines name neither the assignee's identifier,
  its display name nor its exact `trailer`.

It also says `no-commits-yet` for a branch still at its base's tip, `already-merged` when the branch
is fully merged into its base (tick the task and remove its lock), and `permissions-not-configured`
without an `[agents]` table. sk8r never runs the project's checks. `--json` prints the result with
`step_version: 1`. Exit 0 when there are no findings, 1 with findings or when refused (a missing
branch, base or claim), 2 on usage errors.

Plan warnings gain `assignee-inactive` (an open task assigned to an inactive teammate) and
`may-create-invalid` (a task's `may_create` pattern that is not valid). With an `[agents]` table,
doctor adds `agents-lead-missing` (no lead) and `claim-branch-missing` (an open task's `branch`
names no local branch).
