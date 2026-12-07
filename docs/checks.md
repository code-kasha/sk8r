# Checks written into a task

A small model on your own computer can stop half-way, forget a heading or leave out the one number that
mattered, and still say it is done. With checks, the plan says what the finished result must look like, and
`sk8r check` tells the model (and you) whether it does.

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

**Checks are for local models.** They are models you run yourself, for example with Ollama. Larger models from
OpenAI, Anthropic and others come with tools that already help them check their work, so sk8r leaves their
tasks alone.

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
local = true                   # its tasks may carry checks
may_create = ["results/**"]
```

Ask the lead to commit the file after your review. `sk8r team` then shows `[local]` beside the model.

## Use it, step by step

Tell the AI that leads your project what the result needs to look like:

> Give this task to my local model. Under the task in TODO.md, add `check:` lines that say what the finished
> files must look like, following docs/checks.md of sk8r. Show me the task, and commit it after my OK.

1. **Review the checks.** Your lead AI puts them right under the task, indented and starting with `check:`. A blank line
   ends the task's notes, so don't leave one in between.
2. **Ask the lead to commit the plan.** Checks are read from the committed plan. Changes that are not committed don't count, so
   a model cannot pass by editing its own task.
3. **Give the task to the model.** `sk8r brief TODO.md:12` prints its first message. For a local model, the message lists the
   checks in plain words and ends with the command to run when the result is saved.
4. **The model works and runs `sk8r finish TODO.md:12 "..."`.** It runs the checks, and [refuses](finish.md#when-it-refuses) until they pass.
5. **Ask your lead to run `sk8r check TODO.md:12` independently** before you accept the work. It takes a second and changes nothing.
6. **Read the result.** Passing means it has the right form. It does not mean the facts are right.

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

Tell your lead what you know **before** the work starts. Most checks are already described in the task:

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

- **Two to four checks are usually enough.** If a task needs ten, split the task.
- **Take numbers from your notes, not from a guess.** A wrong check sends a model off to break a right result.
- **Don't put the answer in a check.** If the model has to find a total, `mentions 896` gives it away, and a model can write
  it down without working it out.
- **Be careful with `filled`.** When a fact is missing, it can push a model to invent one. The message tells the model to ask,
  but use it only where every cell can really be filled.
- **Allow the usual spellings** of numbers and dates with `|`. Otherwise a good summary fails over "nine" instead of "9".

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

`sk8r status` warns about checks that cannot be used (`check-invalid`) and about checks on a task for a model that is not local
(`check-ignored`). A task that cannot be checked never counts as passed: the command then ends with exit code 1.

For scripts and agents, `sk8r check 12 --json` prints `passed` and one entry per check. Exit codes are 0 when every check passed, 1 when one failed or the task could not be checked, and 2 for a wrong command.

## What checks cannot do

- **They don't know whether a number is right.** A table with the right form and five wrong sums passes. Read the result, or have
  a stronger model recheck it.
- **They don't run anything.** A program can be `valid` and still crash or give wrong answers. Testing a program by running its tests is not part of
  this yet.
- **They don't stop a model.** A model can ignore the message or claim it ran the command. That is why you run it too.

How much do they catch? We applied checks afterwards to the saved results of two rounds of local-model trials, with up to 20 small jobs per model and round. Each check came from the
wording of its task. The last column adds one `mentions` check, for a summary that had lost its facts.

| Wrong results that a model had reported as done | Caught by the task's wording | With `mentions` too |
|---|---|---|
| First round | 2 of 5 | 3 of 5 |
| Second round | 4 of 5 | 4 of 5 |

The three that were missed are a table with wrong numbers and two programs that only a test run would have caught. None of the right results
failed. But we chose the kinds of check **after** seeing what went wrong, so treat this as a first sign and not as a measurement. No model had seen the checks.

Then one local model, Bonsai 2 27B, worked with them in 11 small jobs. It ran `sk8r check` before it finished in all 10 jobs that it
completed, and asked for a missing fact in the other one. All 10 results were right. In three of them it started from a wrong result and
a failed check, and corrected it at the first attempt. This does not show that checks make its work better: it had also solved the new jobs without them.
