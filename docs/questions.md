# When a local model has a question

`sk8r ask` saves a local model's missing fact for a new session. `sk8r status` shows who is waiting.

```text
the model     sk8r ask TODO.md:5 "How many guests signed up for the soup evening?"
the project   keeps it as question 1
you           see it with sk8r status
your chat     finds the number in your notes, or asks you
a new session starts with the answer
```

For tools such as Claude Code or Codex, have the model ask in the chat.

## Contents

- [Set it up once](#set-it-up-once)
- [A full example](#a-full-example)
- [Who may answer](#who-may-answer)
- [When nobody knows the answer](#when-nobody-knows-the-answer)
- [What a good question looks like](#what-a-good-question-looks-like)
- [Where questions are kept](#where-questions-are-kept)
- [When something goes wrong](#when-something-goes-wrong)
- [What this cannot do](#what-this-cannot-do)

The other way to end a session is a result: see [When a local model is done](finish.md).

## Set it up once

Follow [the local model setup](checks.md#set-it-up-once). Use `sk8r pack init --general --master claude-opus-5-5`
for everyday projects or `sk8r pack init --master claude-opus-5-5` for code.

Tell your lead AI which model is local and which paths it may write to. Review its changes to `sk8r.toml`:

```toml
[teammates.bonsai]
display_name = "Bonsai 2 27B"
model = "bonsai-2:27b"         # the name you use in assigned_to
maker = "Local"
local = true                   # it may ask with sk8r ask, and its tasks may carry checks
may_create = ["results/**"]
```

Ask the lead to commit the file after your review. The first message from `sk8r brief` tells the model how to ask.

## A full example

Three take part: **you**, the **master** (the chat that leads your project, here Claude) and **Bonsai**, the local model.

**1. The task.** It says what to do, but not how many guests there are:

```text
- [ ] Work out what to buy · `assigned_to: bonsai-2:27b`
  From data/soup.csv, for all guests. Write results/shopping.csv with the header item,grams.
```

**2. Bonsai gets its first message** from `sk8r brief TODO.md:5`. Among other things, it says:

```text
If a fact you need is missing or unclear, do not guess. Ask for everything you need in one question, then stop:
`sk8r ask TODO.md:5 "your question"`
```

**3. Bonsai asks and stops:**

```text
$ sk8r ask TODO.md:5 "How many guests signed up for the soup evening?"
Saved as question 1. The answer comes in a new session. The session is over. Stop now.
```

**4. You or the master look at the project:**

```text
$ sk8r status
...
Waiting for an answer:
  Question 1: TODO.md:5 Work out what to buy | bonsai-2:27b | 2026-12-04
    How many guests signed up for the soup evening?
```

You don't have to run commands yourself. Send your master:

> My local model has a question. Look at `sk8r status`, find the answer in the project's files and save it with its
> source. If no file has it, ask me. Then add the fact to the task and commit.

**5a. The master finds it** in your notes, and says where:

```text
$ sk8r answer 1 "42 guests" --source notes/signup.md:3
Question 1: How many guests signed up for the soup evening?
Answer: 42 guests (from notes/signup.md:3)
Saved in .team/questions/0001.md. Commit it, and start a new session with `sk8r brief`.
Add the fact to the task 'Work out what to buy' in TODO.md too, so that nobody has to ask again.
```

**5b. Or no file has it.** The master asks you, you say "42, I counted the list", and it saves your words:

```text
$ sk8r answer 1 "42, counted from the paper list" --from-owner
```

**6. The master adds the fact to the task and commits** the plan and the question file. The task then reads
"for all 42 guests".

**7. A new session starts.** `sk8r brief TODO.md:5` now also has:

```text
Questions about this task that are answered:
- How many guests signed up for the soup evening?
  Answer: 42 guests (from notes/signup.md:3)
```



## Who may answer

| Who | When | How |
|---|---|---|
| The master | The fact is in a committed file of the project | `--source <file>`, or `--source <file>:<line>` |
| You, the owner | It is in no file, or it is a decision | `--from-owner`; the master may type it for you |

One of the two is required. **The master never answers from memory or by guessing.** If it knows something that is in no file, that is a reason to ask you.

## When nobody knows the answer

"We don't know" is an answer too, if it says what to do now. Decide one of these, and save it with `--from-owner`:

- **Leave it out:** "The first floor has no reading yet. Leave its cell empty."
- **Use an assumption, and say so:** "Plan for 40 guests. Write 'estimate' in the heading."
- **Wait:** don't answer yet. The question stays in `sk8r status`, and `sk8r brief` tells a new session not to start. Give the model another task.

If you leave a cell empty on purpose, remove a `filled` [check](checks.md) that forbids it.

To withdraw question 1, run `sk8r answer 1 "Withdrawn. Start a fresh session." --from-owner`.
Keep and commit the file. Deleting an uncommitted question can expose an older report.

## What a good question looks like

Ask once, name the source you checked, and request facts or a decision. For example: “data/meters.csv has no new
reading for the first floor. What is it, or should the row stay empty?” If the model keeps asking, have the lead
add the missing facts to a file named in the task.

## Where questions are kept

Each question is a small text file, such as `.team/questions/0001.md`. You can read it without sk8r:

```text
# Question 1

- Task: Work out what to buy
- Place: TODO.md:5
- Model: bonsai-2:27b
- Job: 8b0c41d27e5a
- Sequence: 2
- Asked on: 2026-12-04 18:02:41

## Question

How many guests signed up for the soup evening?

## Answer

42 guests

- Source: notes/signup.md:3
- Answered on: 2026-12-04 18:10:05
- Answer sequence: 3
```

- Commit the question and answer when each is ready. sk8r reads the current branch's working files.
- `sk8r answer` adds one answer. To correct it before work starts, have the lead edit the file and preserve its form.
- Job and sequence identify [the job](finish.md#which-job-a-report-belongs-to). Once the lead adds the fact to the task
  and commits, the next brief starts a new job and no longer lists that question.
- If two branches use one question number, give the incoming file an unused name (e.g. `0002.md`) and matching heading
  (`# Question 2`). Preserve `Sequence` and answer by file number. Questions from the same job and model may share a
  sequence with distinct file numbers. A tie with an answer, report or brief blocks the job.

## When something goes wrong

| What you see | What it means | What to do |
|---|---|---|
| `Question 1 is still waiting for its answer, so this one was not saved` | The model asked twice | Answer question 1. If the second one matters, answer it there too |
| `questions are for local models, and ... is assigned` | The task's model has no `local = true` | Add it, or ask in the chat |
| `the task at ... is already ticked off` | The task is done | Open it again in the plan, or make a new task |
| `no task at TODO.md:5` | The line has moved, or the plan is not committed | Look up the line with `sk8r status` |
| `the source ... is not a committed file of this project, or it is a link` | The file is new, outside the project, only a link, or spelled differently | Commit it first, or use `--from-owner` |
| `question 1 already has an answer` | Someone was faster | Read the file |
| `has the same title as the one at line 9`, or `title-twice` in `sk8r status` | sk8r can't tell which of the two tasks is meant | Rename one of them and commit the plan |
| `question-lost` in `sk8r status` | The task was changed, renamed or removed while its question was open | Answer it and add the fact to the task if it still matters, or save a withdrawal with `--from-owner`. Keep the file |
| `cannot tell the state of this job` | A question or log can't be read, a `Job` or `Sequence` line is missing, or records have a sequence tie | Correct the damaged file or restore it from Git. For a tie, check the records of the job at the sequence in the warning |
| `question-invalid` in `sk8r status` | A question file was edited and lost its form | Compare it with the example above |

## What this cannot do

- **It cannot stop the model.** `sk8r ask` tells it to stop, but only the program that runs the model can end the session. In our tests of local
  models, one asked its question, was told to stop, and ran 111 more commands. Look at whether the session has ended, and end it if it hasn't.
- **It cannot check that the source says so.** sk8r makes sure that the file is in the last commit and has that line, not that the answer is in it. That is why the
  source is shown with every answer.
- **It cannot prove who typed the command.** `--from-owner` means that the words are yours, and the master is trusted to use it only then.
- **It cannot make a model ask.** Some models guess instead. Read the result, and see [checks](checks.md) for mistakes in its form.

## Reference

### A local model's questions: `sk8r ask` and `sk8r answer`

```text
sk8r ask TODO.md:12 "How many guests signed up?"     # the model; then its session is over
sk8r answer 3 "42 guests" --source notes/signup.md:7 # from a committed file of the project
sk8r answer 3 "42 guests" --from-owner               # the owner's words
```

- **`ask`** requires an open, committed task assigned to a `local = true` teammate. It writes
  `.team/questions/<number>.md`. One question may be open per task, with text flattened to one line of up to 2,000 characters.
- **`answer`** requires one of `--source FILE[:LINE]` and `--from-owner`. The source and line must exist in the
  last commit. See [who may answer](#who-may-answer) and [how to withdraw a question](#when-nobody-knows-the-answer).
- Both commands leave the plan and commit history alone and refuse to write through links.

- **Jobs:** see [job identity and sequencing](finish.md#which-job-a-report-belongs-to). The job code is 12 characters.
  Duplicate open titles cause `ask`, `finish` and `sk8r brief` to refuse a local model's task, and status warns with `title-twice`.
  See [question merge rules](#where-questions-are-kept) for ties. `job-sequence-tie` suppresses the outcome.

- **`sk8r brief`** starts with a notice while a question about the task is open, and lists the answered ones. For a local model it also says how to ask.
  Warnings on standard error: `question-open`, `question-invalid`.
- **`sk8r status`** lists open questions under "Waiting for an answer"; with `--json`, `questions` has `open` and the number `answered`, and is left out when there are none.
  Warnings: `question-lost` (the open question's job is no task's job any more), `question-invalid` (the file does not have the form), `job-sequence-tie`, and `jobs-unread` (the committed `sk8r.toml` or plan cannot be read, so the tasks of local models are left out). An open question of the job comes before every later record.
  While a log or question file cannot be read, no local model's task is listed as done, given out or waiting.
- **`sk8r step check`** accepts new question files from a local model, whatever its `may_create` says.
- **Exit codes:** 0 saved (also when the same question is already open); 1 not saved; 2 usage.
