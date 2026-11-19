# Running a team of AI agents with sk8r

The agents kit records who works on a project, what each teammate may do, and how a piece of work
moves from a claim to a merge. It turns rules that usually live as prose in `AGENTS.md` into
settings that sk8r can show, check and print as briefs. It gathers facts and checks them; it never
assigns work, starts threads, runs your checks or merges. People (and the lead) decide.

Every key and command is described in [the reference](reference.md#team-the-registry-and-sk8r-team).

## The idea

- **One lead** owns the records (the plan, the pack, the agreement, the registry): it plans,
  records claims, reviews and merges. Other teammates build the steps assigned to them.
- **Records change only on the records branch** (usually `main`). Work happens on step branches,
  one model per step, merged into a phase branch with `--no-ff` after review.
- **A claim** is a task line in the plan with `assigned_to` and, while in progress, `branch`. It
  counts once it is committed on the records branch.
- **Permissions are an agreement, not a sandbox.** sk8r cannot stop an agent writing a file; it
  reports departures when the lead reviews the step.

## Set it up

1. List the team in `sk8r.toml`, one table per model, using the identifiers your tools report:

   ```toml
   [teammates.claude-opus-5-5]
   display_name = "Claude Opus 5.5"
   maker = "Anthropic"
   role = "Lead: plans, reviews and merges"
   email = "noreply@anthropic.com"

   [teammates.gpt-6-1-sol]
   display_name = "GPT-6.1 Sol"
   model = "gpt-6.1-sol"
   maker = "OpenAI"
   role = "Builder"
   email = "noreply@openai.com"
   may_create = ["src/**", "tests/**"]
   ```

2. Preview and adopt the kit in one approved step:

   ```text
   sk8r team init --lead claude-opus-5-5 --dry-run
   sk8r team init --lead claude-opus-5-5 --yes
   ```

   This adds an `[agents]` table, writes a generated team agreement into `AGENTS.md` (your own text
   is kept) and a `CLAUDE.md` that imports it. `sk8r undo` reverses it.

3. Add what your project needs to `[agents]`: `checks` (the commands to run before every commit,
   shown in briefs), `never_create` (what nobody commits, such as `.env`), and `records` (more files
   that only the lead changes). Commit, then `sk8r team refresh` keeps the agreement in step;
   `sk8r team refresh --check` in CI fails when it is stale.

`sk8r team` shows the result: the lead, each teammate's role, permissions, trailer and open tasks.

## The loop for one step

1. **Claim** (the lead, on `main`): add `` · `assigned_to: gpt-6.1-sol` · `branch: phase-2-api` `` to the
   task, optionally `` · `may_create: docs/api/**` `` for this task only, and commit.
2. **Start** the step: `sk8r step new phase-2-api --from phase-2-backend` checks the committed claim,
   a clean checkout and the base, shows the plan and asks once. `--create-base` starts a new phase
   branch from `main`.
3. **Brief** the builder: `sk8r brief phase-2-api --from phase-2-backend` prints the brief to paste
   as its first message. Anything missing is marked `<to fill: ...>`, never guessed.
4. **Build**: the builder works only on its branch, commits with its `Co-Authored-By` trailer and
   sends a `[HANDOFF]` message when done.
5. **Review**: `sk8r step check phase-2-api --from phase-2-backend` lists files created outside the
   builder's permissions, files nobody may commit, records changed off `main` and commits without
   the builder's trailer. Work merged in from `main` is not counted against the builder.
6. **Merge and close** (the lead): merge the step into the phase branch with `--no-ff`, then tick the
   task and remove its `branch` field on `main`. `sk8r step check` says `already-merged` when the
   branch is in; doctor warns about claims whose branch does not exist.

## Checks that keep it honest

- `sk8r status` and `sk8r team` read the records branch's committed plan and registry from any
  other branch, so a step branch cannot widen its own permissions.
- Doctor, with `[agents]`: `agents-lead-missing`, `claim-branch-missing`, `agents-block-stale`,
  `entry-file-missing`.
- Plan warnings: `unknown-teammate`, `assignee-inactive`, `duplicate-branch`, `may-create-invalid`.

Keep former teammates with `active = false`: old tasks still resolve, and new assignments to them
are flagged.
