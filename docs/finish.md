# When a local model is done

`sk8r finish` checks the local model's result, records what it did and tells it to stop.

```text
$ sk8r finish TODO.md:5 "Worked out the water for both flats."
results/water.csv is saved (3 lines):
  flat,used
  A,12
  B,9
All 2 checks passed. The task is reported as done. The session is complete. Reply with one sentence and stop.
```

A [local model session](agents.md#give-a-small-task-to-a-local-model) ends with `sk8r finish` or a [question](questions.md).

## Contents

- [Set it up once](#set-it-up-once)
- [A full example](#a-full-example)
- [When it refuses](#when-it-refuses)
- [What you see in the status](#what-you-see-in-the-status)
- [When a session ends without a result](#when-a-session-ends-without-a-result)
- [When the result is not good enough](#when-the-result-is-not-good-enough)
- [The model's log](#the-models-log)
- [When something goes wrong](#when-something-goes-wrong)
- [What this cannot do](#what-this-cannot-do)

## Set it up once

Follow [the local model setup](checks.md#set-it-up-once). Use `sk8r pack init --general --master claude-opus-5-5`
for everyday projects or `sk8r pack init --master claude-opus-5-5` for code.

Tell your lead AI which model is local and which paths it may write to. Review its changes to `sk8r.toml`:

```toml
[teammates.bonsai]
display_name = "Bonsai 2 27B"
model = "bonsai-2:27b"         # the name you use in assigned_to
maker = "Local"
local = true                   # it ends its sessions with sk8r finish
may_create = ["results/**"]    # where its results belong
email = "noreply@example.com"  # example address for the commit credit
```

Ask the lead to commit the file after your review. The first message from `sk8r brief` tells the model what to run.

## A full example

Three take part: **you**, the **master** (the chat that leads your project, here Claude) and **Bonsai**, the local model.

**1. The task**, in the committed plan, with two [checks](checks.md):

```text
- [ ] Work out the water · `assigned_to: bonsai-2:27b`
  From data/meters.csv, new reading minus old reading for each flat. Write results/water.csv with the header flat,used.
  check: results/water.csv header flat,used
  check: results/water.csv same-as data/meters.csv flat
```

**2. The master prints the first message** with `sk8r brief TODO.md:5`, and you give it to Bonsai. It has the task, the checks, where files may be created
and how to ask. It says not to use Git, and it ends with:

```text
When the result is saved, run this as your last command:
`sk8r finish TODO.md:5 "what you did, in one or two sentences"`
```

**3. Bonsai works and runs the command.** If something is missing, the command says what. If not, the session is complete.

**4. The master looks at the project:**

```text
$ sk8r status
...
Reported done, waiting for the lead:
  L5: Work out the water | bonsai-2:27b | 2026-12-04 19:20:07
    results/water.csv: Worked out the water for both flats.
```

You don't have to run commands yourself. Send your master:

> My local model is done. Look at `sk8r status` and read the result, not only the checks. Recheck a few of the numbers yourself.
> If it is right, commit the result together with the model's log, and tick the task. If it isn't, tell me what is wrong.

**5. The master commits and ticks the task.** The commit should name the model that did the work, so that `sk8r step check` and your history know it:

```text
Work out the water for both flats

Co-Authored-By: Bonsai 2 27B (bonsai-2:27b) <noreply@example.com>
```

## When it refuses

The command then prints `Not finished:` and the next step. Nothing is written, and the model can run it again.

| It refuses when | What the model is told |
|---|---|
| A check fails, or a file named by a check is missing or empty | Which check, and what was found; correct it, or ask if a fact is missing |
| The task has no checks and no file with content was created or changed since it was first given out | Where new files belong |
| The task has no checks, and sk8r has no note of when it was given out | Ask: only the lead can correct that, with a check or by running `sk8r brief` before the work |
| The result is a link, or it or a file that it is compared with changes while the command looks at it | Save it as a regular file, or wait until the program that writes it has ended |
| A question about the task has no answer yet, or a question file cannot be read | Stop now |
| A file of the lead was changed: the plan, the rules, `sk8r.toml`, another model's log. Also when a check names that file, or when a draft in it is gone | Undo only your own change, or say with `sk8r ask` that it wasn't you |
| The task is already ticked off | Stop now |

**It never repairs anything itself.** A changed plan may be your own edit, so sk8r doesn't put the old one back.
What was already changed when the first message was printed is not held against the model.

## What you see in the status

| In `sk8r status` | It means | What to do |
|---|---|---|
| `Reported done, waiting for the lead` | The model ran `sk8r finish`, and it passed | Read the result, commit, tick the task |
| `the same result as in an earlier report` | Nothing in the result has changed since a report before this one | If you had sent it back, the model didn't correct it |
| `changed since then: results/water.csv` | The file is not the one that was reported | Find out who changed it before you accept it |
| `comparison-failed` | The reported result no longer passes a `same-as` check | Run the task's checks again and look at both files |
| `also new or changed: ...` | More files than the result were created or changed | Look at them; delete or commit them yourself |
| `Given out, no result yet` | The first message was printed after the last report or question, and nothing came since | See the next section |
| `Waiting for an answer` | The model [asked](questions.md), and the question has no answer in this checkout | Answer, and start a new session |

Tasks leave these lists when they are ticked in the committed plan.

### Which job a report belongs to

A **job** uses the committed title, assignee, note lines and set of `may_create` patterns. Renaming its branch
or reordering its patterns keeps the same job. Changing those task fields and committing starts a new one.

Each brief, report, question and answer takes the next sequence number. The highest decides what status shows,
except that an open question keeps the job waiting. Branches share private `sk8r brief` notes in one checkout
and hold their own question files. To withdraw a question, use [an owner answer](questions.md#when-nobody-knows-the-answer).

## When a session ends without a result

The status is the same for a session still working and one that stopped. If it ended or is looping, inspect its
files, then run `sk8r brief` and start a new session. If it happens twice, split the task or use a stronger model.

`sk8r brief` notes when you printed an open local task, even if you only read it. The note lives in Git's private folder.

## When the result is not good enough

1. Tell your lead what is wrong, for example "Flat B: the new reading is 219, not 210". Review the task update and ask
   the lead to commit it. That makes it a new job, so the old report leaves `Reported done` at once.
2. Run `sk8r brief` again and start a new session with it. The status then shows the task as given out.
3. When the model finishes, its log gets a second entry. The first one stays.

Running `sk8r finish` twice adds one report. After a fresh brief it can report the same result, flagged in status.
Say exactly what must change.

Changing `assigned_to` also starts a new job. A previous model's report stays in its log. Without checks, an unchanged
file from the old model does not count as the new model's result. With checks, the current file counts regardless
of who wrote it. Returning to the original assignee with the original task text revives that job's last report until
the next `sk8r brief`.

## The model's log

Each local model has its own file, such as `.team/logs/builder-bonsai.md`. You can read it without sk8r:

```text
# Work log: Bonsai 2 27B (bonsai-2:27b)

Entries are added and never changed.

## 1. 2026-12-04 19:20:07: Work out the water

- Reported as: done
- Model: bonsai-2:27b
- Task: TODO.md:5
- Job: 23fc7f863ed0
- Sequence: 2
- Result: results/water.csv (sha256 3f2a90c1d7be)
- What was done: Worked out the water for both flats.
```

The log defaults to the model's key. Set `log = "water.md"` in its table for a different, unique file.
`sha256` identifies the file version checked later. Job and Sequence identify the [job](#which-job-a-report-belongs-to).
The `Task` line is for readers because line numbers move. Commit the log with the result.

Use unique titles, including for recurring tasks (e.g. “Read the meters, May”). Two open tasks with the same
title are ambiguous. Re-adding a task with exactly the same wording can revive its old report.

## When something goes wrong

| What you see | What it means | What to do |
|---|---|---|
| `this command is for local models` | The task's model has no `local = true` | Add it, or review the work as usual |
| `Only the lead can correct that` | A check in the plan is written wrongly | Correct it and commit; `sk8r status` names it |
| `no task at TODO.md:5` | The line has moved, or the plan is not committed | Look up the line with `sk8r status`, and print the message again |
| `these files belong to the lead` although the model didn't touch them | You or another chat changed them while it worked | Commit or undo your change. The model can then run the command again |
| `.team/questions/0001.md cannot be read` | Someone edited the file and it lost its form, so sk8r can't tell which task waits for an answer | Correct it like the example in [Questions](questions.md), or restore it from Git |
| `another sk8r command is still working` | Only one command at a time may write, so that no entry is lost. It waited for 30 seconds | Run it again. If it stays, see [A lock that stays](#a-lock-that-stays). Don't delete `.sk8r.lock` while a command may still be working: an entry can get lost |
| `note-not-saved` from `sk8r brief` | It couldn't write its note into Git's folder, for example because the chat that ran it may not write there | Run `sk8r brief` yourself in a terminal, or add a `check:` line to the task |
| `has the same title as the one at line 9`, or `title-twice` in `sk8r status` | sk8r can't tell which of the two tasks is meant | Rename one of them and commit the plan |
| `cannot tell the state of this job` | A log or question file can't be read, an entry lacks its `Job` or `Sequence` line, or the job has a sequence tie | Correct the damaged file or restore it from Git. For conflicts between question files, follow [the merge instructions](questions.md#where-questions-are-kept). Until the tie is resolved, the job is left out of the status lists |
| `log-invalid` in `sk8r status` | The log is not UTF-8 text, or is a link | Open it in an editor and save it as UTF-8 |
| The task is missing from `Reported done` | It was renamed, or the entry was edited and lost its form | Compare the entry with the example above |

### A lock that stays

While a command writes, Windows and WSL (Windows Subsystem for Linux) show `.sk8r.lock` in the project's folder. It disappears by itself, even when the command is killed. There is
one exception: a command that is killed **in WSL** leaves an empty folder with this name, and Windows then waits for it.

- **You still use WSL:** run `sk8r brief` for a local model's task there once, in the same project. It takes the folder over and removes it.
- **Otherwise:** restart the computer, so that certainly no command is working any more. If `.sk8r.lock` is still there, delete it.

## What this cannot do

Review the result yourself. [Checks](checks.md) validate the form. The command cannot end the model's session
or prove who changed a file. A model that skips the command stays under `Given out, no result yet`.

## Reference

### A local model's last command: `sk8r finish`

```text
sk8r finish TODO.md:12 "Worked out the water for both flats."   # the model; then its session is over
```

- **It works** for an open task of the committed plan that is assigned to a teammate with `local = true`. The text becomes one line of at most 2,000 characters.
- **Result files** are the ones that the task's checks name. Without checks, they are the changed files and the new files that `may_create` allows; records and `.team/` don't count.
- See [When it refuses](#when-it-refuses) for the conditions that prevent a report.
- **It writes** one entry to the model's log, `.team/logs/<log>`, and nothing else. It doesn't commit, change the plan or write through links. Each entry names its model, and
  only those of the assigned model count. The same result again adds nothing, except after a new `sk8r brief`.
- **`sk8r status`** lists such tasks until they are ticked. With `--json`: `reported_done` (with `results`, `changed_since` and `same_as_before`) and `no_result`
  (`sk8r brief` was run, and there was no report and no question since); both are left out when empty. Warning: `log-invalid`.
- **`sk8r step check`** accepts a local model's own log, whatever its `may_create` says.
- **Exit codes:** 0 reported as done (also when it already was); 1 not finished; 2 usage.
