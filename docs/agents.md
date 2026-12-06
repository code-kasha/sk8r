# Several AI models on one project

Want one model to plan a trip and another to check the budget? Open a new chat in the same project and
pick the other model. Both read the same files. Ask the first chat to wrap up before you switch.

Choose one **master** to look after the plan and review the work. The settings call it the **lead**. In T3 Code, use **New thread**, pick the
same project, and choose a model in the new thread's model picker. Try the switch with [the birthday example](first-try.md).

For regular work with several models, write down who takes each task and where they can work. sk8r can print
the instructions for a task, show you who has work, and check that a branch followed the agreement. You decide who does what.

## Give a small task to a local model

1. Ask the master to name the files the task should produce and write [checks](checks.md) for them. For a table, start with its column headings.
2. Give the local model the message from `sk8r brief`. It gets the task, the files it can write and the checks to run.
3. If it needs a fact, it [saves a question](questions.md). You or the master answer, then start a fresh chat with a new brief.
4. When it has a result, it [runs the checks and files a report](finish.md). The master reads the result and decides whether to accept it.

Local models are the ones you run on your computer. Register one with `local = true` and set its `may_create` paths
as shown in [the checks guide](checks.md#set-it-up-once).

## The idea

- **One lead** owns the records (the plan, the pack, the agreement, the registry): it plans,
  records claims, reviews and merges. Other teammates build the steps assigned to them.
- **Records change only on the records branch** (usually `main`). Work happens on step branches,
  one model per step. After review, the lead merges the work into a phase branch. Use `--no-ff` to record a merge commit.
  See the [word list](words.md) for Git terms.
- **A claim** names the model for a task with `assigned_to`. While it works, `branch` names where it works.
  The claim counts once the lead commits it on the records branch.
- **The agreement helps you review the work.** `sk8r step check` reports changes outside the recorded permissions.

## Set it up

1. List the team in `sk8r.toml`, one table per model, using the identifiers your tools report:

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

   `sk8r pack init` can write these tables for you: it asks for the master (the lead) and the other
   models. Add `may_create` and roles yourself.

2. Preview and adopt the kit in one approved step:

   ```text
   sk8r team init --lead claude-opus-5-5 --dry-run
   sk8r team init --lead claude-opus-5-5 --yes
   ```

   This adds an `[agents]` table, writes a generated team agreement into `AGENTS.md` (your own text
   is kept) and a `CLAUDE.md` that imports it. `sk8r undo` reverses it.

3. Add what your project needs to `[agents]`: `checks` (project commands such as a test suite, shown in briefs for models that commit), `never_create` (what nobody commits, such as `.env`), and `records` (more files
   that only the lead changes). Use `check:` lines in `TODO.md` to test a local model's result. Commit, then `sk8r team refresh` keeps the agreement in step;
   `sk8r team refresh --check` in CI fails when it is stale.

`sk8r team` shows the result: the lead, each teammate's role, permissions, trailer and open tasks.

## The loop for one step

For a local model, the lead gives out the task by its plan line, such as `TODO.md:12`. Use this branch
workflow for a model that makes its own commits.

1. **Claim** (the lead, on `main`): add `` · `assigned_to: gpt-6.2-sol` · `branch: phase-2-api` `` to the
   task, optionally `` · `may_create: docs/api/**` `` for this task only, and commit. The middle dot separates fields.
2. **Start** the step: `sk8r step new phase-2-api --from phase-2-backend` checks the committed claim,
   a clean checkout and the base, shows the plan and asks once. `--create-base` starts a new phase
   branch from `main`.
3. **Brief** the builder: `sk8r brief phase-2-api --from phase-2-backend` prints the brief to paste
   as its first message. Anything missing is marked `<to fill: ...>`, never guessed.
4. **Build**: the builder works only on its branch, commits with its `Co-Authored-By` trailer and
   sends a `[HANDOFF]` message when done. For a [local model](#give-a-small-task-to-a-local-model), the lead commits
   the result and log with the model's `Co-Authored-By` line.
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
- Plan warnings: `unknown-teammate`, `assignee-inactive`, `duplicate-branch`, `may-create-invalid`,
  `check-invalid`, `check-ignored`.

Keep former teammates with `active = false`: old tasks still resolve, and new assignments to them
are flagged.

For the settings and command options, see [the team reference](team-reference.md#team-the-registry-and-sk8r-team).
