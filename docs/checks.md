# Checks written into a task

Put checks in the task to describe the expected files. `sk8r check` tells you whether the local model's result matches.

```text
- [ ] Sort the berry notes into a table · `assigned_to: bonsai-2:27b`
  Read notes/berries.txt and write results/berries.csv.
  check: results/berries.csv header item,pounds
  check: results/berries.csv rows 5
```

```text
$ sk8r check TODO.md:12
TODO.md:12 Sort the berry notes into a table
  pass  results/berries.csv: the first line is exactly item,pounds, and every row has as many columns
  FAIL  results/berries.csv: has 5 rows below the first line
        found 4
1 of 2 checks failed. Fix the result and run this again.
```

Checks apply to [local models](agents.md#give-a-small-task-to-a-local-model).

## Contents

- [Set it up once](#set-it-up-once)
- [Use it, step by step](#use-it-step-by-step)
- [The kinds of check](#the-kinds-of-check)
- [Which checks to write](#which-checks-to-write)
- [Examples to copy](#examples-to-copy)
- [When something goes wrong](#when-something-goes-wrong)
- [What checks cannot do](#what-checks-cannot-do)

When the model misses a fact, it can ask: see [When a local model has a question](questions.md).
When it is done, it runs `sk8r finish`, which runs the checks too: see [When a local model is done](finish.md).

## Set it up once

Choose a [master model](briefing.md#the-master-model-and-the-other-models) so `sk8r brief` can fill in the instructions.
Use `sk8r pack init --general --master claude-opus-5-5` for an everyday project or
`sk8r pack init --master claude-opus-5-5` for code.

Tell your lead AI which model is local and which paths it may write to. Review its changes to `sk8r.toml`:

```toml
[teammates.bonsai]
display_name = "Bonsai 2 27B"
model = "bonsai-2:27b"         # the name you use in assigned_to
maker = "Local"
local = true                   # its tasks may carry checks
may_create = ["results/**"]
```

Ask the lead to commit the file after your review. `sk8r team` then shows `[local]` beside the model.

## Use it, step by step

Tell the AI that leads your project what the result needs to look like:

> Give this task to my local model. Under the task in TODO.md, add `check:` lines that say what the finished
> files must look like, following docs/checks.md of sk8r. Show me the task, and commit it after my OK.

1. Review the indented `check:` lines directly below the task. A blank line ends its notes.
2. Have the lead commit the plan so the checks count.
3. Give the model the output of `sk8r brief TODO.md:12`, including its checks and finish instructions.
4. The model runs `sk8r finish TODO.md:12 "..."`. It [refuses](finish.md#when-it-refuses) until the checks pass.
5. Run `sk8r check TODO.md:12` independently, then read the result before accepting it.

A task can be named by its line (`12` or `TODO.md:12`) or, when it has one, by its branch. Lines move when the plan is
edited, so look at the title that `sk8r check` prints first.

## The kinds of check

Every check is `check: <file> <kind> <value>`. The file is a path inside the project, with forward slashes. Put it in double quotes if it has spaces: `check: "my notes/a b.csv" rows 3`.

### For any file

| Kind | Passes when | Example |
|---|---|---|
| `exists` | The file is there and not empty | `check: results/report.md exists` |
| `header` | Its first line is exactly this. In a `.csv` file, every row must also have as many columns | `check: results/berries.csv header item,pounds` |

### For tables (CSV)

| Kind | Passes when | Example |
|---|---|---|
| `rows` | It has this many rows below the first line; empty lines don't count, but a line with only commas or spaces does | `check: results/berries.csv rows 5` |
| `filled` | No cell is empty, in the columns you name or in all of them | `check: results/water.csv filled` |
| `decimals` | Every number in the columns has exactly this many decimals; `0` means whole numbers | `check: results/costs.csv decimals 2 euros` |
| `dates` | Every date in the columns is a real one, written as YYYY-MM-DD | `check: results/loans.csv dates out,back` |
| `one-of` | The column has only the entries you list | `check: results/repairs.csv one-of status open,done` |
| `sorted` | The rows are in this order. A `-` before a column puts the highest or last first | `check: results/scores.csv sorted -points,name` |
| `unique` | No two rows have the same entries in these columns together | `check: results/hours.csv unique name,date` |
| `same-as` | The column has the same entries, in the same order, as a column of another table | `check: results/costs.csv same-as data/trips.csv name` |

### For texts

| Kind | Passes when | Example |
|---|---|---|
| `mentions` | Every word, number or phrase in the list appears | `check: results/summary.md mentions 284, "6 weeks"` |
| `without` | None of them appears | `check: results/letter.md without TODO, "[name]"` |
| `max-words` | It has at most this many words | `check: results/summary.md max-words 150` |

### For programs and settings

| Kind | Passes when | Example |
|---|---|---|
| `valid` | A `.json`, `.toml` or `.py` file can be read without mistakes in its form. A program is **not** run | `check: tools/bill.py valid` |

### Good to know

- Every kind except `exists` also fails when the file is missing or empty, so you don't need `exists` beside them.
- **Columns** are named as in the first line, with the same capitals. Put a name with a comma or, in `one-of` and `same-as`, a space in double quotes.
- `header` cares about capitals and spaces: `item,pounds` is not `Item, Pounds`. Spaces at the end of the line don't matter.
- The first line of a table is always taken as the heading and not counted.
- `decimals`, `dates` and `one-of` skip empty cells, because some may be meant to be empty. Add `filled` when they may not be.
- `decimals` wants plain numbers: `1200.00`, without a currency sign or a comma.
- `sorted` compares numbers by their value when the whole column has numbers, and everything else as text, without
  looking at capitals or accents. Dates sort correctly when they are written as YYYY-MM-DD.
- `same-as` takes a second column when the other table calls it something else: `same-as data/trips.csv name person`. It reads the
  other table as it is in the folder now, so look at whether the model changed it.
- `mentions` and `without` separate their list with commas. Put something that contains a comma in quotes: `"1,200"`.
- They ignore capitals and line breaks, and look for whole words and numbers. `284` is not found in `1284` or
  `284.5`, and `week` is not found in `weeks`.
- `mentions` accepts other ways to write the same thing with `|`: `"9|nine"`, `"1 May|May 1"`.
- `max-words` counts what stands between spaces, so it doesn't work for languages that are written without them.
- `valid` refuses `NaN` and `Infinity` in a `.json` file. Python writes them, but they are not JSON, and other programs can't read them.
- A `.csv` file with a double quote that is never closed, or with text after a closing one, fails every check for tables and `header`.
- `valid` reads a `.py` file with the Python that runs sk8r. A program written for a newer Python can fail it.

## Which checks to write

Translate the task's criteria into checks before the model starts.

| Your task says | Check |
|---|---|
| "with the header name,euros" | `header name,euros` |
| "in the order of trips.csv", "for everyone in the list" | `same-as data/trips.csv name` |
| "with two decimals" | `decimals 2 euros` |
| "rounded up to whole litres" | `decimals 0 litres` |
| "the day as YYYY-MM-DD" | `dates day` |
| "the status, which is open or done" | `one-of status open,done` |
| "sort by date, and by name on the same date" | `sorted date,name` |
| "one row per person and day" | `unique name,date` |
| "at most 150 words" | `max-words 150` |
| "keep every amount and name" | `mentions` with those that must not be lost |

Aim for two to four checks. Split a task that needs ten. Use known values from your notes. A check such as
`mentions 896` gives away a total the model should calculate. Reserve `filled` for required, known values.
Accept equivalent formats with `|`, such as “nine” and “9”.

## Examples to copy

A calculation for each person in a list:

```text
- [ ] Work out the travel costs · `assigned_to: bonsai-2:27b`
  From data/trips.csv, 0.28 per kilometre, there and back. Write results/travel.csv with the header name,euros.
  check: results/travel.csv header name,euros
  check: results/travel.csv same-as data/trips.csv name
  check: results/travel.csv decimals 2 euros
```

Notes turned into a table:

```text
- [ ] List the hours people really worked · `assigned_to: bonsai-2:27b`
  From notes/march.txt. One row per person and day, the date as YYYY-MM-DD. Sort by date, and by name on the same date.
  Write results/hours.csv with the header name,date,hours.
  check: results/hours.csv header name,date,hours
  check: results/hours.csv dates date
  check: results/hours.csv sorted date,name
  check: results/hours.csv unique name,date
```

A summary that must keep its facts:

```text
- [ ] Summarize the phone line test · `assigned_to: bonsai-2:27b`
  Read the three files in notes/ and write results/summary.md, at most 150 words.
  check: results/summary.md mentions 284, "6 weeks|six weeks", Oskar, "1 February|February 1"
  check: results/summary.md max-words 150
```

Two files from one task:

```text
- [ ] Sort the receipts · `assigned_to: bonsai-2:27b`
  Write receipts/sorted.csv and list anything unclear in receipts/questions.md.
  check: receipts/sorted.csv header date,shop,amount
  check: receipts/questions.md exists
```

## When something goes wrong

| What you see | What it means | What to do |
|---|---|---|
| `checks are for local models, and ... is assigned` | The task's model has no `local = true` | Add it, or review the work without checks |
| `the task has no checks` | No `check:` line right under the task in the committed plan | Commit the plan; look for a blank line before the checks |
| `the plan has a check that cannot be used` | A check is written wrongly; the message says how | Fix the line and commit |
| `no task at TODO.md:12` | The line has moved, or the plan is not committed | Look up the line with `sk8r status` |
| `it is not UTF-8 text` | The file was saved in another text format, which older PowerShell does by default | Have the model save it as UTF-8 |
| `the first line is 'Hall,2235'` | The heading is missing | Have the model add it |
| `the first line has 4, but row 5 (Yusuf) has 3 columns` | A row is too short or too long | An empty cell still needs its comma; text with a comma needs quotes |
| `a double quote is opened and never closed`, or `there is text after a closing double quote` | Other programs would read the table wrongly | Put the whole cell in quotes, and write a quote inside it twice: `"The ""big"" one"` |
| `the first line has no column euros` | The heading has another name | Correct the heading, or the check if you wrote it differently |
| `row 2 (first floor) has nothing in used` | A cell is empty | Find out whether the fact was there. If it wasn't, give it to the model |

See [Reference](#reference) for warnings and JSON output.

## What checks cannot do

Checks verify form. Read the result to catch wrong sums, run tests to catch runtime bugs and rerun
`sk8r check` yourself if a model ignores it.

In two trials with up to 20 small jobs per model and round, we applied checks derived from the task after seeing the results.

| Wrong results that a model had reported as done | Caught by the task's wording | With `mentions` too |
|---|---|---|
| First round | 2 of 5 | 3 of 5 |
| Second round | 4 of 5 | 4 of 5 |

The checks missed a table with wrong numbers and two programs that needed a test run. No correct result failed.
The models had not seen these checks. In a later 11-job trial, Bonsai 2 27B ran `sk8r check` on all ten completed jobs
and asked one question. All ten results were correct, including three it fixed after its first check. It also solved
those jobs without checks.

## Reference

### Checks in a local model's task: `sk8r check`

```text
sk8r check TODO.md:12          # or the line alone, or the branch the task claims
sk8r check 12 --json           # check_version, source, task, passed, results
```



See [The kinds of check](#the-kinds-of-check) for syntax and examples.

- **What is read:** the checks come from the records branch's committed plan, the files from the working folder. A file must be inside the project
  (links that lead out are refused), UTF-8 for every kind but `exists`, and at most 20 MB. Nothing is written and nothing is run.
- **Never a silent pass:** a task without checks, with an invalid one, or assigned to a teammate that is not local is an error.
- **The brief** of such a task lists its checks; an invalid one is left out and named on standard error (`check-invalid`).
- **Plan warnings:** `check-invalid`, and `check-ignored` for valid checks on an open task whose assignee is not local. Other notes that start with
  "check:" keep their meaning.
- **Exit codes:** 0 every check passed; 1 one failed or the task cannot be checked; 2 usage.
