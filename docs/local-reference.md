# Local model command reference

## Checks in a local model's task: `sk8r check`

```text
sk8r check TODO.md:12          # or the line alone, or the branch the task claims
sk8r check 12 --json           # check_version, source, task, passed, results
```

For a task assigned to a teammate with `local = true`, indented lines under it of the form `check: <file> <kind> [value]` say what the
result must look like. [Checks written into a task](checks.md) explains how to use them, with examples.

- **Any file:** `exists` (not empty); `header <exact first line>`, which in a `.csv` file also wants every row to have as many columns.
- **Tables (CSV, first line is the heading, empty rows not counted):** `rows <number>`, `filled [columns]`, `decimals <number> <columns>`, `dates <columns>`
  (YYYY-MM-DD), `one-of <column> <entries>`, `sorted <columns>` (`-column` for highest or last first), `unique <columns>` and
  `same-as <file> <column> [column in that file]`. All but `rows` fail on a row with more or fewer columns than the heading.
- **Texts:** `mentions <words>` (whole words, any letter case; `9|nine` accepts either), `without <words>` and `max-words <number>`.
- **Form only:** `valid`, for `.json`, `.toml` and `.py` files. They are parsed and never run.
- Columns, entries and words are lists separated by commas.
- **What is read:** the checks come from the records branch's committed plan, the files from the working folder. A file must be inside the project
  (links that lead out are refused), UTF-8 for every kind but `exists`, and at most 20 MB. Nothing is written and nothing is run.
- **Never a silent pass:** a task without checks, with an invalid one, or assigned to a teammate that is not local is an error.
- **The brief** of such a task lists its checks; an invalid one is left out and named on standard error (`check-invalid`).
- **Plan warnings:** `check-invalid`, and `check-ignored` for valid checks on an open task whose assignee is not local. Other notes that start with
  "check:" keep their meaning.
- **Exit codes:** 0 every check passed; 1 one failed or the task cannot be checked; 2 usage.

## A local model's questions: `sk8r ask` and `sk8r answer`

```text
sk8r ask TODO.md:12 "How many guests signed up?"     # the model; then its session is over
sk8r answer 3 "42 guests" --source notes/signup.md:7 # from a committed file of the project
sk8r answer 3 "42 guests" --from-owner               # the owner's words
```

[When a local model has a question](questions.md) explains how to use them, with a full example.

- **`ask`** works for an open task of the committed plan that is assigned to a teammate with `local = true`. It writes `.team/questions/<number>.md` in the
  working folder. While a question is open, another one for the same task is not saved. The text becomes one line of at most 2,000 characters.
- **`answer`** needs exactly one of `--source FILE[:LINE]` and `--from-owner`. The file must be in the last commit and have that line; what it says is not
  checked. An answered question is not changed again. To withdraw a question, record the owner's decision with
  `--from-owner` and keep the file. sk8r cannot detect a question deleted by hand before it was committed.
- **Neither command** changes the plan, commits, or writes through links.
- **Jobs:** briefs, questions, answers and reports belong to a job, a 12-character code made from the committed task's title, assignee, note lines and set of `may_create` patterns. Each record takes the next
  number of its job, and the highest decides. If several open tasks have the same title, `ask`, `finish` and `sk8r brief` refuse a local model's task, and `sk8r status` warns with `title-twice`.
  After a merge, questions from the same job and model can share a sequence when their file numbers differ.
  A tie involving a brief, report or answer still produces `job-sequence-tie` and suppresses the job's outcome.
- **`sk8r brief`** starts with a notice while a question about the task is open, and lists the answered ones. For a local model it also says how to ask.
  Warnings on standard error: `question-open`, `question-invalid`.
- **`sk8r status`** lists open questions under "Waiting for an answer"; with `--json`, `questions` has `open` and the number `answered`, and is left out when there are none.
  Warnings: `question-lost` (the open question's job is no task's job any more), `question-invalid` (the file does not have the form), `job-sequence-tie`, and `jobs-unread` (the committed `sk8r.toml` or plan cannot be read, so the tasks of local models are left out). An open question of the job comes before every later record.
  While a log or question file cannot be read, no local model's task is listed as done, given out or waiting.
- **`sk8r step check`** accepts new question files from a local model, whatever its `may_create` says.
- **Exit codes:** 0 saved (also when the same question is already open); 1 not saved; 2 usage.

## A local model's last command: `sk8r finish`

```text
sk8r finish TODO.md:12 "Worked out the water for both flats."   # the model; then its session is over
```

[When a local model is done](finish.md) explains how to use it, with a full example.

- **It works** for an open task of the committed plan that is assigned to a teammate with `local = true`. The text becomes one line of at most 2,000 characters.
- **Result files** are the ones that the task's checks name. Without checks, they are the changed files and the new files that `may_create` allows; records and `.team/` don't count.
- **It refuses** when a check fails or cannot be used, when no result is saved, when a question about the task is open, and when a record, `sk8r.toml` or another log in
  `.team/logs/` is not as in the last commit, unless it was already so when `sk8r brief` was run.
- **It writes** one entry to the model's log, `.team/logs/<log>`, and nothing else. It doesn't commit, change the plan or write through links. Each entry names its model, and
  only those of the assigned model count. The same result again adds nothing, except after a new `sk8r brief`.
- **`sk8r status`** lists such tasks until they are ticked. With `--json`: `reported_done` (with `results`, `changed_since` and `same_as_before`) and `no_result`
  (`sk8r brief` was run, and there was no report and no question since); both are left out when empty. Warning: `log-invalid`.
- **`sk8r step check`** accepts a local model's own log, whatever its `may_create` says.
- **Exit codes:** 0 reported as done (also when it already was); 1 not finished; 2 usage.
