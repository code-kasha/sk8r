# sk8r reference

Every command and setting in detail. Start with the [README](../README.md) for the overview.

## Setting a project up in T3

Install sk8r once per machine (`uv tool install sk8r`; the latest unreleased code: `uv tool install git+https://github.com/code-kasha/sk8r`) and make sure `sk8r` is on PATH (`uv tool update-shell`). Then,
in a T3 Code thread for your project, ask the model:

> Set this project up with sk8r; follow `sk8r guide`.

The model checks readiness and shows you the whole plan as a numbered list (configuration,
`t3.json`, T3 buttons, setup commands, `.env` keys to add, start checks). After **one yes** it
carries all of it out and reports four states separately. In detail, it writes `sk8r.toml` and the buttons themselves: it finds
the T3 project id (`t3_project_list`, matching the folder) and passes `--t3-project <id>`, so
sk8r writes the buttons straight into T3's settings. **The buttons appear in T3; if they don’t, press Ctrl+R.**
sk8r remembers the id on this machine, so later runs need no `--t3-project`. Without a project
id, sk8r writes `t3.json` instead; T3 has no import for it, so add the buttons by hand in T3's
project settings or rerun from a T3 thread.

**Undo.** sk8r records every change it makes in a project (under Git's own folder):
`sk8r.toml`, `t3.json`, its T3 buttons, setup records, and files or folders that setup created.
`sk8r undo --dry-run` lists them newest first; `sk8r undo --yes` reverses them, restoring the T3
buttons it replaced. Anything someone changed since is reported and left alone. `sk8r guide --json` gives the same instructions as data. sk8r itself never calls a
model and never edits T3's internal state.

## `sk8r run`: identify, install, register, verify

`sk8r run` takes a repository to run buttons in T3 Code in one command:

```text
sk8r run --dry-run                     show everything, write nothing
sk8r run                               identify, check, then confirm each write
sk8r run --preset <name> --set k=v     choose the preset when detection is not sure
sk8r run --t3 auto|file|settings|tool|both|off   where the buttons go (default auto, below)
sk8r run --t3-project <id>            the T3 project whose buttons sk8r writes (remembered after)
sk8r run --t3-defaults                also write your T3 model and thread defaults into that project
sk8r t3 clean [--dry-run] [--yes]     remove sk8r buttons left in T3's settings, after asking
sk8r undo [--dry-run] [--yes]         reverse every change sk8r made in this project
sk8r run --no-setup|--no-env|--no-verify   leave parts out of the one-approval plan
sk8r verify <profile> --tab <t>       launch a tab, wait for an HTTP answer, stop it
sk8r run --json                        one result object for the model in T3
sk8r start <profile> --tab <t> --here  run one tab in the current terminal (what each script runs)
```

1. **Identify.** Without profiles in `sk8r.toml`, it detects the matching preset and appends its
   profiles and the setup for your choices. An existing `sk8r.toml` with profiles is never rewritten.
2. **Check.** It runs `sk8r doctor`; blocks stop here, warnings do not.
3. **Register.** One T3 script per tab (`sk8r start <profile> --tab <tab> --here`) and one per
   setup (`sk8r setup <profile> --yes`). Ids follow T3's rule: 1 to 24 of `a-z`, `0-9` and
   `-`; a longer one keeps its start and ends in a short hash. `auto` (the default) means
   `settings` when the T3 project is known (given now, or remembered from an earlier run on this
   machine) and `file` otherwise. `file` merges them into the repository's `t3.json`,
   replacing only scripts whose id starts with `sk8r-`; `settings` writes them into T3's own
   settings for that project (`~/.t3/userdata/settings.json`, override with
   `--t3-settings` or `SK8R_T3_SETTINGS`), after a backup in sk8r's own folder, replacing only
   sk8r's entries; `both` does both. `tool` remains for T3's project tool, whose scripts the
   current T3 does not display. A profile that doctor blocks (a missing `requires` path, say) is
   left out, with a warning; the other profiles still get their buttons.

A new project without `sk8r.toml` is normal: doctor reports `config-missing` as a warning. Only
a single full preset match is chosen automatically. Preset choices are inferred from the
project's files and the preview says where each came from; a `--set` you pass always wins:
`poetry.lock` → poetry, `uv.lock` → uv, `requirements.txt` → venv, `pyproject.toml` alone → uv;
`pnpm-lock.yaml`, `yarn.lock`, `package-lock.json` pick the Node tool. With `venv`, setup creates
`.venv` and installs the requirements, and every command (LAN variants too) runs that venv's
Python (`{venv_python}`), with no activation needed. Choosing `plain` next to a requirements file
warns, and doctor reports `python-deps-unmanaged`. The `django` preset covers Django with
`manage.py` at the repository root.

**Setup is recorded.** Setup entries may list `inputs` (such as the requirements or lock file;
for uv and Poetry the presets watch only the lock file, which covers the dependencies, so editing
tool settings in `pyproject.toml` does not ask for setup).
When an entry's commands all succeed, `sk8r setup` records it under Git's own folder
(`git rev-parse --git-path sk8r/setup`, per worktree, never committed). Until then, or after an
input changes, doctor reports `setup-needed`, and `sk8r start` refuses the tabs that depend on
that setup, pointing to the setup button. It never installs on its own. Entries are independent:
a failed `pnpm install` does not stop the Python venv.

**App settings.** A profile's `[run.<profile>.env]` names the file the app reads (default `.env`;
Django presets: beside `manage.py`), takes the keys that matter from its example file (default
`.env.example`) plus any listed in `required`, and gives local-development defaults (Django
presets: a generated `SECRET_KEY`, `DEBUG=True`, `ALLOWED_HOSTS=localhost,127.0.0.1`; never a
database). A default fills only a key the example lists or `required` names; without either,
nothing is written. `sk8r setup` and `sk8r run` show the file and key names before writing. Setup
adds a key only when it is missing or empty, never changes a value you set, and shows key names
only, never values. Until setup has filled them, doctor reports `env-missing` and `sk8r start`
waits; keys from the example without a default only warn (`env-unset`). `sk8r undo` reverses these
edits while the lines are unchanged.

**Start check.** Tabs may set `check_url` (Django presets: `/admin/login/`; Vite: port 5173) and
`check_timeout`. `sk8r verify` refuses if the port is already in use, starts the tab in the
background, waits for any HTTP answer, stops its own process tree and confirms the port is free.
Only a real answer counts as *launched*; otherwise the app's last log lines are shown. Each such tab
also gets a "check" button in T3.

**Repairing a generated profile.** `sk8r init --preset <name> [--set k=v] --replace <profile>
--dry-run` shows a diff; approve with `--yes`. Only a profile that `sk8r init` generated and nobody
edited is replaced; otherwise the diff is printed for a manual edit. Afterwards run `sk8r run`
again to refresh the T3 buttons.

**Four states, reported separately:** *configured* (`sk8r.toml` written), *dependencies
installed* (setup recorded), *dry-run verified* (doctor or `--dry-run` passed: programs and paths
exist, nothing more), and *launched* (the application actually started).

Every write is shown first and needs a yes or `--yes`; without a terminal it exits 1
("confirmation required"). Settings: optional per-tab `preview_url`, per-profile
`setup_on_worktree` (requires command approval), and `[t3] register`. Doctor adds
`t3-file-stale`, `t3-file-invalid`, `t3-worktree-untrusted` and `t3-leftovers`, and for
profiles added from a project preset (`.sk8r/presets/`), `preset-drift` and `preset-invalid`.

Automatic worktree setup (`setup_on_worktree`) is enabled only after command approval.
Doctor reports `t3-worktree-untrusted` for automatic setup in an unapproved repository;
review with `sk8r trust` or rewrite with `sk8r run --t3 file`. Freshness compares
against the current approval, so revoking approval requires refreshing enabled buttons.

sk8r disables Git core.fsmonitor for every Git invocation. Clone untrusted projects
rather than opening copied folders: other configuration in a copied `.git` remains
Git's responsibility.

Details: [docs/run.md](docs/run.md).

Profiles can declare setup (`[[run.<profile>.setup]]`: `description`, `dir`, `commands`,
optional `ready` paths). `sk8r setup <profile>` prints every folder and command and runs them
only after an interactive yes or `--yes`; without a terminal and without `--yes` it exits 1
("confirmation required"). It stops at the first failure, then runs the profile's doctor
checks. Presets add the setup that matches your choices (for example `uv sync`,
`poetry install`, `pnpm install`).

Windows limit: npm-style `.cmd` shims such as `pnpm.cmd` go through batch-file parsing,
so quotes and `%` inside their arguments cannot be passed reliably; ordinary arguments are fine.
Verified on Windows and Linux (including a real tmux launch); macOS is covered by CI but has not been tried by hand yet.

## Launching: `sk8r start` and presets

```text
sk8r config check                      validate sk8r.toml without running anything
sk8r start                             list profiles and variants (same as --list)
sk8r start dev [variant] --dry-run     print the exact plan: tabs, folders, commands
sk8r start dev [variant]               check the profile, then launch it
sk8r start dev --no-check             launch without the readiness checks
sk8r doctor [profile [variant]]        check readiness without changing anything
sk8r start dev --launcher print        auto (default), wt, tmux, terminal or print
sk8r setup dev [--dry-run] [--yes]     show, confirm and run the profile's declared setup
sk8r shortcut powershell|bash|zsh      print a `start` function to add to your shell
sk8r presets list                      the preset catalogue, with this project's own (.sk8r/presets)
sk8r presets show <name> [--set k=v]   the exact profiles a preset would add
sk8r presets detect                    which presets match this repository (read-only)
sk8r init --preset <name> [--set k=v] [--rename old=new] [--dry-run]
                                       add a preset's profiles to sk8r.toml
```

Every printed plan names the program each command runs (`program: <full path>`, or `not found`).
A bare name such as `git` is looked up only in the absolute folders on `PATH`, never in the
current or project folder; a path such as `.venv/bin/python` must stay inside the repository.

Presets are data files that `init` copies into your `sk8r.toml`, appending without rewriting
anything; the committed file stays the only thing that runs. See
[docs/presets.md](docs/presets.md) for the catalogue and
[docs/contributing-presets.md](docs/contributing-presets.md) to add one.

Launchers: Windows Terminal with a PowerShell 7 tab per process (your profile loads);
a detached tmux session on Linux and on macOS when tmux is installed (attach with the
printed `tmux attach-session`, or `switch-client` inside tmux; an existing session of the
same name is reported, never replaced); Terminal.app windows on macOS otherwise. With
`auto`, a missing terminal prints the commands to run by hand; an explicitly requested
launcher that is missing is an error. sk8r never kills processes or frees ports.
`sk8r shortcut` only prints; nothing edits your shell profile. In PowerShell the `start`
function replaces the standard `start` alias of `Start-Process` (use `Start-Process` itself to
open other programs); a custom `start` alias is kept and the snippet stops with an error.

`sk8r run <profile>` (the old launch form) exits 2 with "launching moved to sk8r start <profile>".

## `sk8r doctor`: readiness check

`sk8r doctor` says whether a project is ready to run, and what to do when it is not. It
changes nothing and runs no project commands; the only program it starts is `git --version`.
It checks, in order: Python (3.11 or later), sk8r and whether `sk8r` on `PATH` is this
installation, Git (2.15 or later); the repository (a commit, a valid `sk8r.toml`, the records
branch, the plan and pack); which terminal launcher `auto` picks; and each profile (or the one
named): tab folders, `requires` paths and whether each command's program is found, either on
`PATH` or as a path inside the repository (on Windows `.venv/Scripts/python` finds
`python.exe`).

```text
sk8r doctor                 every check, grouped, blocks first
sk8r doctor dev [variant]   only the dev profile's checks after the general ones
sk8r doctor --json          one object: doctor_version 1, ready, findings
```

Each finding has a stable `code` (for example `program-missing`, `requires-missing`,
`launcher-fallback`), a `level` (`ok`, `warn`, `block`), a subject, a message and a fix; the
codes are listed in `src/sk8r/doctor.py`. A missing plan or pack, a terminal fallback and a
reftable repository it cannot read are warnings. Exit 0 when nothing blocks, 1 when
something does, 2 on usage errors.

`sk8r start` runs the selected profile's checks first and starts nothing while one blocks,
printing the findings and fixes; `--dry-run` shows them with the plan, and `--no-check` skips
them. A declared setup whose `ready` paths are missing gives a `setup-needed` warning with
`sk8r setup <profile>` as its fix. A ready check cannot promise an application starts: configuration, credentials and
application bugs can still stop it.

## Project status

`sk8r status` reports the checkout (branch or detached HEAD, uncommitted changes), where the
plan was read from, progress per phase, the current phase, next tasks per teammate, branch
locks and plan warnings.

**The records branch.** Set it with `[project] records_branch`. When it is not set, sk8r uses the
local `main` branch if it exists, otherwise `master`, otherwise the branch you have checked out
(even before its first commit); `sk8r config check` marks that choice `(inferred)`. A detached
HEAD in a repository with neither `main` nor `master` needs the setting: `status` says so, and
`pack` and the commit hook skip. A configured branch that does not exist keeps its error in
`status` and its `records-branch-missing` warning in doctor.

On any branch other than the records branch it reads the records
branch's committed plan without switching. `sk8r status --json` gives the same facts as one
versioned object. It never writes.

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
- Files that use these keys need sk8r 1.1 or later; older versions reject unknown keys.

`sk8r team` shows the lead, records, `never_create` and checks, then each teammate with its role,
strengths, delivery, what it may create, its trailer and its open tasks with their branches. It
also lists assignees missing from the registry and the number of unassigned open tasks. Like
`sk8r status`, off the records branch it reads the records branch's committed `sk8r.toml` and plan,
so editing the registry on a step branch changes nothing (and `status` reports the disagreement).
`--json` prints one object with `team_version: 1`. It never writes.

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
sk8r step new phase-4-step-new --from phase-4-agents-kit --dry-run
sk8r step new phase-4-step-new --from phase-4-agents-kit            # asks once
sk8r step new phase-5-first --from phase-5-playbook --create-base   # the phase branch is new
```

A step starts from a **claim**: an open task carrying `assigned_to` and `branch`, committed on the
records branch. sk8r never writes the claim; the lead records it. `step new` reads the committed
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
sk8r brief phase-4-brief --from phase-4-agents-kit   # by the branch a task claims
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
The base is not recorded anywhere, so name it with `--from`. Read-only.

### Reviewing a step: `sk8r step check`

```text
sk8r step check phase-4-brief --from phase-4-agents-kit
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

## Context pack

Adopt the workflow with `sk8r pack init --dry-run`, then `sk8r pack init --yes`
after reviewing the numbered plan. `--json` emits a machine-readable plan.
Without `--yes`, an interactive terminal asks once; noninteractive execution refuses.
`--project PATH` selects the repository. Dry runs write nothing.

`--plan PATH` and `--pack PATH` choose paths when the project has not configured
them. Existing configured values win and are reported. Adoption detects `TODO.md`
or `todo.md`, or creates a minimal phased list. Existing task lists and handwritten
pack content are preserved. It creates or extends `sk8r.toml`, adds a marked
start-here block to `AGENTS.md`, then refreshes on the records branch without staging.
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

Markers must each be alone on a line, starting in the first column. On any other branch the
command does nothing and exits 0.

### Projects that are not code: `sk8r pack init --general`

For a project that is not code, such as a game setup, a writing project or a home lab,
`sk8r pack init --general` adopts the light setup: the briefing, a plan and a dated log, with no run
profiles, tests, lint or step branches. It is the same one-approval, journalled and undoable
adoption, with these differences:

- The briefing comes from a general template: *What this project is*, *Where things live* (each
  place outside the folder and what it holds), *Current state*, *Rules for sessions*, *Next step* and
  *Open questions*. Its rules say to back up anything outside the folder, and check the backup is
  complete, before changing it.
- The log is found (`log.md`, `LOG.md` or `docs/log.md`, exact spelling kept) or created as
  `log.md` with a first dated entry; `--log PATH` chooses another path.
- `sk8r.toml` gains `kind = "general"` and `log` in `[project]`. The log counts as a record.
- `AGENTS.md`'s start-here block tells a session to read the briefing, the plan and the latest log
  entries, back up before changing anything outside the folder, and record what it did in the log.

In a general project, `sk8r doctor` stops after the repository and records checks and reports
`project-general` (ok), `log-missing` (warn) when the configured log is gone and
`general-run-profiles` (warn) when `sk8r.toml` still has run profiles; it runs no trust, launcher,
profile or T3 checks. `sk8r run` refuses and points to `status`, `pack` and `doctor`. Adoption
refuses a `sk8r.toml` with `kind = "code"` or with run profiles. `sk8r status` and `sk8r pack` work
as for any project.

## Commit hook and agent reminders

Install locally with `uv tool install .` from the sk8r checkout (Python 3.11+), then check
`sk8r --version`; use `uv tool install --reinstall .` after upgrading. Development uses
`uv sync` and `uv run sk8r`.

Optional commit hook: `sk8r hook show` prints the wrapper and manual integration steps. Check
`core.hooksPath` and keep any existing hook; nothing installs automatically. The hook reads the
staged plan and settings, skips a pack with unstaged edits, stages only the pack and always
exits 0, so it never blocks a commit.

For Claude Code, `sk8r remind claude --show-config` prints an optional settings snippet to merge
by hand; it reminds the model when the pack is stale after a commit and never refreshes anything
itself. Other agents can follow the portable post-commit routine. Details: [docs/hooks.md](docs/hooks.md).


## Repository trust: `sk8r trust`

A repository's `sk8r.toml` decides what sk8r runs. Before `sk8r start` (including the T3 run
buttons), `sk8r setup` and `sk8r verify` run a project's commands, you approve them once on
this machine; any later change to them asks again and shows what changed.

```text
sk8r trust                 show the commands, each with the program it runs, and their state
sk8r trust --yes           approve them on this machine
sk8r trust --revoke        remove the approval
sk8r trust --json          the same facts as one versioned object (trust_version 1)
```

What counts: every tab and setup command with its folder, variants, `requires`, automatic
worktree setup, start-check URLs, and app-setting files and default names (values are shown
only as a short tag, never printed). Their SHA-256 is the fingerprint you approve.

- Approvals are stored per user in `trust.json` beside `defaults.toml`, keyed by the
  repository's folder, never inside a repository: a copied repository cannot arrive approved.
- Without approval, `start`, `setup` and `verify` show the commands and ask; without a terminal
  they refuse and point to `sk8r trust`. `setup --yes` (what the T3 setup button runs) confirms
  the setup only; it never approves commands you have not seen.
- `sk8r run`'s plan includes the commands whenever they are new or changed, so its one approval
  (or `--yes` after you approved the plan in chat) covers them.
- Configuration that sk8r writes itself (`sk8r run` from a preset, `sk8r init`) is approved
  automatically, unless the file already held commands you had not approved.
- When the commands changed, `sk8r trust` and the approval prompt list them all and then,
  last, right above the question, what changed: `added: ...` and `removed: ...` lines. Doctor's
  `trust-changed` names up to three of them.
- `sk8r doctor` reports `trust-needed`, `trust-changed` or `trust-ready`; `start --dry-run`
  shows the state without asking. Commands that only read (`status`, `pack`, `doctor`) need no
  approval.

Trust covers what sk8r runs, not what the project's own code does once it runs: approving
`python manage.py runserver` trusts that project's code, as running it by hand would.

## Your defaults

`sk8r defaults` (or `--json`) shows user preferences and their sources; `defaults path`
prints the location. Windows uses `%APPDATA%\sk8r\defaults.toml`; other platforms use
`$XDG_CONFIG_HOME/sk8r/defaults.toml` or `~/.config/sk8r/defaults.toml`.
`SK8R_DEFAULTS` or global `--defaults PATH` selects another file.

`defaults init --yes` creates a commented template, refusing an existing file.
`defaults set run.launcher tmux` and `defaults unset run.launcher` edit one setting
atomically, preserving comments and line endings. These writes have no project journal.

Schema version 1 supports `[choices]`, `[run]` (`launcher`, `check_timeout`), `[t3]`
(`register`, `settings`), `[t3.project]` (`model = { instance = "claudeAgent", model =
"claude-opus-5-5" }`, `thread_env_mode = "local"` or `"worktree"`) and `[env.defaults]`.
Flags win over project settings, file inference, user defaults and preset defaults.
Environment defaults merge under the profile's defaults; existing application values
are preserved and diagnostics show names only.

T3 project defaults share the buttons' backed-up atomic write and project undo, and are
written only with `run --t3-defaults` (D20). Existing different T3 values are kept unless
`run --t3-defaults-override` is supplied.
`--t3-settings` wins over `SK8R_T3_SETTINGS`, user defaults and the built-in path.

Set a T3 model with `sk8r defaults set t3.project.model claudeAgent/claude-opus-5-5`
(the first slash separates instance from model), or a TOML inline table with `instance`
and `model`. Once configured, `defaults set t3.project.model.instance otherAgent` and
`defaults set t3.project.model.model other-model` update one field and preserve the other.
Both fields are required; unset the whole model with `defaults unset t3.project.model`.
Choice defaults are checked against the union of each parameter's choices in the shipped
presets when set. Settings replace commented template lines in place, and unset restores
the template in files created by `defaults init`.

Start checks only fetch loopback URLs: `localhost` (case-insensitive, optional trailing dot),
`127.0.0.0/8`, or `[::1]`, with optional ports. Other `check_url` hosts are configuration
errors. `preview_url` may name any host and is passed to the editor; it is used as a
check fallback only when loopback. External-only previews get no check button or start-check step.

Status JSON version 1 includes `task_list.available` and `task_list.suggestion`. Missing default task lists are optional when `project.plan` was omitted; status succeeds and suggests `sk8r pack init`. Doctor reports absent unconfigured plan/pack documents at `ok` level; explicitly configured missing paths still warn. Pack refresh skips absent unconfigured documents without writing.
