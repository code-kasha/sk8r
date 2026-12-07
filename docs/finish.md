# When a local model is done

A small model on your own computer can do the work well and still not know how to stop. It runs the same thing again, tries
to save its work in Git where it may not, or says "done" without a file. `sk8r finish` is its one last command: it looks at the
result, writes down what was done and tells the model to stop.

```text
$ sk8r finish TODO.md:5 "Worked out the water for both flats."
results/water.csv is saved (3 lines):
  flat,used
  A,12
  B,9
All 2 checks passed. The task is reported as done. The session is complete. Reply with one sentence and stop.
```

Every session of a local model should end in one of two ways: with `sk8r finish`, or with a
[question](questions.md). `sk8r status` shows you when neither has happened.

**This is for local models**, the ones you run yourself, for example with Ollama. In an app such as Claude Code or
Codex, a larger model can commit its own work and tell you about it.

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

Choose a **master** to look after the plan. sk8r saves this choice under `[agents]` in `sk8r.toml`.
If this is a new everyday project, run `sk8r pack init --general --master claude-opus-5-5` or ask the chat to set it up.
For code, run `sk8r pack init --master claude-opus-5-5`. Use the name of the model you want as master.
The task message from `sk8r brief` needs this choice to fill in the model's instructions.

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

A **job** comes from the committed task's title, assigned model, note lines and set of `may_create` patterns.
Change any of these and commit to start a new job. Only records for that job count. Renaming its branch or reordering
its patterns keeps the same job.

Each brief, report, question and answer gets the next number of its job. The highest number decides what status shows.
An open question keeps the task waiting until it has an answer. Branches in the same checkout share its private
`sk8r brief` notes. Each branch has its own question files.
To drop a question, save an owner answer that withdraws it and keep the file. Deleting an uncommitted question can
expose an older report as current. See [When nobody knows the answer](questions.md#when-nobody-knows-the-answer).

## When a session ends without a result

`Given out, no result yet` looks the same for a model that is still working and for one that gave up, because sk8r doesn't see
the session. Look at the window where the model runs:

- **It is still working.** Let it.
- **It has ended, or goes in circles.** End it. Look at what it left in the project, then print the message again with `sk8r brief` and start a **new** session.
  A new one starts with everything it needs; telling the old one to go on rarely helps.
- **It happens a second time.** The task is probably too big or unclear. Split it, or give it to a larger model.

The time is noted on this computer only, in Git's own folder, when `sk8r brief` is run for a local model's open task. Nothing is added to your project.
If you printed the message only to read it, the task shows up too. That does no harm.

## When the result is not good enough

1. Tell your lead what is wrong, for example "Flat B: the new reading is 219, not 210". Review the task update and ask
   the lead to commit it. That makes it a new job, so the old report leaves `Reported done` at once.
2. Run `sk8r brief` again and start a new session with it. The status then shows the task as given out.
3. When the model finishes, its log gets a second entry. The first one stays.

Running `sk8r finish` twice in one session adds nothing. If the new session leaves the old result unchanged, it is reported again, and the status says
`the same result as in an earlier report`. So say clearly in the task what has to change.

**Giving the task to another model:** ask the lead to change `assigned_to`, commit after review, and run `sk8r brief` again. That is a new job too. The first model's report stays in its log,
but it no longer counts, and a file that it left is not taken for the new model's result until the new model changes it. If the task has checks, they look at the file as
it is, whoever made it. If the task goes back to the first model with exactly the same words, it is the first job again, and its last report counts again until you run `sk8r brief`.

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

- **The name** comes from the model's key in `sk8r.toml`. To choose another, ask the lead to set `log = "water.md"` in its table. Two models can't share one.
- **The short code** after `sha256` is made from the file's contents. It is how sk8r sees that a file was changed later.
- **Commit it with the result.** The command doesn't commit anything.
- **Job and Sequence** say which [job](#which-job-a-report-belongs-to) the entry belongs to and where it comes in it. The line in `Task` is only for people, because lines move.
- **Give every task its own title**, also one that comes again: "Read the meters, May" and not only "Read the meters". Two open tasks with one title can't be told apart,
  so the commands refuse both. A task that you remove and later add again with exactly the same words is the same job, and its old report shows again.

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

- **It doesn't know whether the result is right.** It runs the [checks](checks.md), which look at the form. Someone has to read the result.
- **It cannot stop the model.** It tells the model to stop, but only the program that runs the model can end the session.
- **It cannot prove who changed a file.** It only sees that a file is not as it was.
- **It cannot make a model run it.** If a model says "done" without running it, the task stays under `Given out, no result yet`.
