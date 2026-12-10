# Everyday projects

Keep an everyday project's briefing, plan and log in one folder. [Set up sk8r](start.md), try a [birthday plan](first-try.md),
or jump to [checkpoints](#add-folders-and-checkpoints) for files outside the folder and [sharing](#share-a-list) for local exports.
See [everyday project settings](briefing.md#projects-that-are-not-code-sk8r-pack-init---general).

## The simple version: notes only

1. **Set it up** in a new folder. Run `git init` once to start its history, then preview the setup.

   ```text
   git init
   sk8r pack init --general --dry-run
   sk8r pack init --general
   ```

   Choose the [master model](briefing.md#the-master-model-and-the-other-models) when asked. With `--yes`, pass it
   explicitly: `sk8r pack init --general --master claude-opus-5-5 --yes`. See [the files created](README.md#files-that-sk8r-uses).
   `sk8r undo` reverses the setup.

2. **Ask your AI to fill in the briefing and plan.** Tell it what you know and review what it writes. For a trip:

   ```markdown
   ## Current state

   Lisbon, 10 to 13 April. Budget $1,200 for everything; $650 is spent on flights and the stay.

   ## Next step

   Day 1, Alfama and the castle. Done when the review and the day's expenses are written down.
   ```

   Ask the chat to commit, run `sk8r pack` and commit the refresh. Check progress with `sk8r status`.

3. **Work in chats.** Ask “What's next?” and follow [the wrap-up routine](start.md#four-habits-that-make-it-work).

## A full example: a trip

A Lisbon trip with a $1,200 budget:

| File | What goes in it | When |
|---|---|---|
| `TODO.md` | The plan in four phases | Before the trip, then ticked off |
| `places.md` | Each place with your review | Every evening |
| `expenses.csv` | One line per expense | When you book, then every evening |
| `trip-report.md` | The finished report | Back home |

**Part 1: plan and book.** Tell the chat how much you have and what you want to see. It writes the plan,
and you book the flights and the stay. On day 2 of the trip, the plan looks like this:

```markdown
# Lisbon trip

## Phase 1: Plan and book

- [x] Confirm the budget: $1,200 for everything.
- [x] Choose the dates and the places to see.
- [x] Book the flights.
- [x] Book the stay.

## Phase 2: On the trip

- [x] Day 1: Alfama and the castle.
- [x] Day 2: Belém.
- [ ] Day 3: day trip to Sintra.
- [ ] Day 4: food market, then the flight home.

## Phase 3: Expenses

- [ ] Record every expense in expenses.csv, each evening.
- [ ] Compare the total with the budget.

## Phase 4: Report

- [ ] Write trip-report.md: places, reviews and expenses.
```

**Part 2: the trip.** Each evening, tell the chat what you did and what you thought of it. It ticks off the
day and adds your words to `places.md`:

```markdown
## Belém, 11 April

- Monastery: 5/5. Worth the queue.
- Tower: 2/5. Too crowded.
```

**Part 3: the expenses.** Mention them in the same message. By the end, `expenses.csv` holds the bookings
and the trip, and opens in any spreadsheet:

```text
date,category,what,amount
2027-03-02,Flights,Return flights,310
2027-03-03,Stay,Guesthouse (3 nights),340
2027-04-10,Food,Dinner in Alfama,34
2027-04-10,Activities,Castle ticket,17
2027-04-11,Transport,Two-day transport pass,15
2027-04-11,Food,Lunch and pastries in Belém,29
2027-04-12,Transport,Train to Sintra and back,6
2027-04-12,Activities,Palace ticket,22
2027-04-12,Food,Dinner,41
2027-04-13,Food,Market lunch,26
2027-04-13,Gifts,Tiles and sardines,38
2027-04-13,Transport,Taxi to the airport,18
```

**The report.** Back home, say "Write the trip report". The chat has everything it needs in the folder:

```markdown
# Lisbon, 10 to 13 April

## Money

| Category | Spent |
|---|---:|
| Flights | $310 |
| Stay | $340 |
| Food | $130 |
| Activities | $39 |
| Transport | $39 |
| Gifts | $38 |
| **Total** | **$896** |

Budget $1,200, so $304 left.

## Places and reviews

**Belém:** the monastery was worth the queue (5/5). The tower was too crowded (2/5).
```

A real report would cover every day. sk8r does not add up the money or check the reviews: ask the chat to
recalculate the total from `expenses.csv`, and read the report before you send it to anyone. To share it
without private paths, see [Share a list](#share-a-list).

## More ideas

| Project | Things you might say | What the next chat already knows |
|---|---|---|
| **Job search** | "Help me prepare for Friday's interview." | The roles you want, where you applied, who replied and what they asked |
| **Writing a book** | "Draft the scene where they meet." "What did we decide about the ending?" | The outline, the characters, the style rules and every decision with its date |
| **Paperwork and taxes** | "Which documents are still missing?" | What has been sent, what is due and where each document is kept |
| **Learning something** | "Quiz me on last week's topics." | What you have covered, what was hard and what comes next |
| **A big decision** | "Add this laptop to the comparison." | What matters to you, the options so far and why some were dropped |
| **Organising an event** | "Who hasn't answered yet?" | Guests, suppliers, costs and deadlines |
| **Home computers and network** | "The printer is offline again." | Your devices, and what fixed it last time |
| **A side project** | "Where did I leave off last weekend?" | What's done, what you decided and the next task |

This works as long as it is written down. End each chat with "Wrap up", as in the
[four habits](start.md#four-habits-that-make-it-work).

### Job search

Keep your application spreadsheet. Use the briefing and plan for the work around it, such as tailoring CVs and
preparing for interviews across several chats. sk8r has no account or server. Your chat app handles its own data.

## The rule: back up first

Before changing outside folders, run `sk8r checkpoint guard`. Exit 0 means every folder matches a reliable,
verified checkpoint. Exit 1 means save a checkpoint first. `switch` enforces this for its own writes.

## Add folders and checkpoints

A commit saves the plan and notes in Git. A checkpoint copies the files in the outside folders you name.
Ask your chat to help you set up the paths and show you what will be copied.

1. **Tell your AI which folders to add to `sk8r.toml`.** Review the paths and the patterns that leave out files
   you can download again. For example:

   ```toml
   [folders.manuscript]
   base = "documents"
   path = "My Book"
   exclude = ["**/*.tmp"]
   holds = "The chapters"

   [folders.contracts]
   path = "D:/Papers/Contracts"
   holds = "Signed agreements"
   private = true            # sk8r share never exports from it

   [checkpoints]
   dir = "E:/Checkpoints/my-book"
   ```

   See [checkpoint settings](#folders-outside-the-project-and-checkpoints-sk8r-checkpoint) for bases and size limits.

2. **Save the first checkpoint.** Close the programs that use the folders, then:

   ```text
   sk8r checkpoint save baseline --dry-run
   sk8r checkpoint save baseline --yes
   sk8r checkpoint guard
   ```

   ```text
   Protection: protected (2026-12-03T06:57:03Z); current state saved
   ```

Ask your AI to commit the reviewed notes and `sk8r.toml`. Checkpoints stay outside the repository. They are private copies
and may hold account details.

## Day to day with checkpoints

- **Before a change:** run `sk8r checkpoint guard`. If it says `changed since`, save a new checkpoint
  first.
- **After a change that works:** `sk8r checkpoint save draft-1 --note "Sent to the first readers"`.
- **To return to a state:** preview, then switch.

  ```text
  sk8r checkpoint switch draft-1 --folder manuscript --dry-run
  sk8r checkpoint switch draft-1 --folder manuscript --yes
  ```

  Read the plan, including what will be removed. The output names the safety checkpoint:

  ```text
  Switched: every file matches 20261203T065703Z-draft-1.
  To go back: sk8r checkpoint switch 20261203T065705Z-before-draft-1
  ```

- **At the end of a session:** follow the [wrap-up routine](start.md#four-habits-that-make-it-work).

## Share a list

Tell your AI which project files to list in `sk8r.toml` and review the change. Then preview and create a local copy.

```toml
[share]
include = ["trip-report.md", "expenses.csv"]
```

```text
sk8r share --dry-run
sk8r share --yes
```

sk8r replaces your home folder, user name and machine name with placeholders, and refuses likely
secrets and private folders. Read the export before you post it: the checks cannot recognise every
secret. sk8r sends nothing anywhere.

## Limits

- `sk8r checkpoint switch` needs the programs that use the folders to be closed. It stops if a file is in use.
- Checkpoints are full copies. Large folders take time and space, and sk8r never deletes old
  checkpoints, including safety ones. Remove the ones you don't need yourself.
- Links inside a folder are recorded, not followed or recreated.
- [Switching hard-linked files](#folders-outside-the-project-and-checkpoints-sk8r-checkpoint)
  can break the link between two names for the same file.
- sk8r copies and compares files. Open the restored files in the program that uses them to check that they work.
- Hands-on switching trials with real data have been limited to Windows and one kind of folder. Linux is covered
  by the test suite.

## Reference

### Shareable lists: `sk8r share`

Each `[share] include` entry is a repository-relative path to a UTF-8 file. The default export path is
`share/<project>/<timestamp>/` beside the user defaults file. Use
`--to DIR` for a new directory outside the project, or when the project name cannot be used as a
directory name. Use `--project PATH` to select a repository and `--json` for one result object.
Applying in JSON mode requires `--yes`.

The placeholders are `<home>`, `<user>` and `<machine>`. A generated README counts replacements by file.
The command also refuses links and filenames containing local identifiers.

For `.json` files, share checks decoded strings, including object keys, and keeps other formatting.
It refuses invalid JSON or a replacement that would give distinct keys the same name.

### Folders outside the project and checkpoints: `sk8r checkpoint`

Settings for the [checkpoint workflow](#add-folders-and-checkpoints):

```toml
[folders.editor-settings]
base = "appdata"                          # home, documents, appdata, localappdata or saved_games
path = "DraftDesk"                        # relative to the base
holds = "Editor settings"                 # shown in the briefing

[folders.manuscript]
path = "D:/Writing/Field Notes"           # absolute (a drive or / path, or ~/) when there is no base
include = ["chapters/**", "notes/**"]     # default: everything
exclude = ["**/*.log"]
max_size = "5 GB"                         # default 2 GB; decimal units

[checkpoints]
dir = "E:/Checkpoints/field-notes"         # default: sk8r's user folder, checkpoints/<project>/
```

- **Bases** are found per platform. On Windows, `documents` and `saved_games` are the known
  folders (they follow redirection such as OneDrive), `appdata` is `%APPDATA%` and `localappdata`
  `%LOCALAPPDATA%`. On Linux, `appdata` is `XDG_CONFIG_HOME` or `~/.config` and `localappdata`
  `XDG_DATA_HOME` or `~/.local/share`. The `saved_games` base is available on Windows.
- **Another machine** can use its own location. Ask your AI to set it in the user's `defaults.toml`, for example
  `[folders."<project>".manuscript] path = "E:/Writing/Field Notes"`. `[checkpoints] dir` there is
  used (with `/<project>` added) when `sk8r.toml` sets none.
- **Refused:** a folder that is missing, the home folder or a drive root itself, the project or a
  folder inside it, a folder containing the project, and a checkpoint folder inside the project or
  overlapping a declared folder. Patterns are case-sensitive. Links are recorded, never followed.

```text
sk8r checkpoint save LABEL [--note TEXT] [--folder NAME]... [--dry-run] [--yes] [--json]
sk8r checkpoint list [--json]
sk8r checkpoint verify LABEL|--latest [--quick] [--json]
sk8r checkpoint guard [--folder NAME]... [--quick] [--json]
sk8r checkpoint switch LABEL [--folder NAME]... [--allow-hard-links] [--dry-run] [--yes] [--json]
```

`save` measures every folder first and refuses, copying nothing, when one is missing, covers no
files or is over its `max_size`. It shows the plan and asks once. Each file is hashed while it is
read, written with its modification time, then read back and hashed again; the checkpoint is
written as `<UTC time>-<label>.partial` and renamed when finished. A file that cannot be read (for
example, locked by a running app), changes while it is read, or does not read
back the same makes its folder *incomplete*. Exit 0 only when the checkpoint is reliable.

Each checkpoint holds `folders/<name>/...`, a README and `checkpoint.json` version 1 with label, note, kind,
time, folder locations, status and problems, and each file's size, modification time and SHA-256.
`sk8r undo` leaves checkpoints in place.

`verify` re-reads every file (`--quick`: presence and sizes) and also reports files that are not
listed; exit 0 when reliable. `list` shows each checkpoint with its kind, folders, size and
whether its sizes still match.

`guard` compares live paths, sizes and modification times after checkpoint verification. `sk8r status` adds a
`Protection:` line (sizes only) and `protection` in JSON. Doctor reports `backup-missing` (block), `backup-stale`
(warn), `backup-ready`, `folder-missing` (warn) and `checkpoints-invalid` (block). The generated briefing lists
configured folders only, so its output is machine-independent.

`sk8r checkpoint switch LABEL` makes the declared folders match a checkpoint. It refuses unless
every declared folder has a reliable checkpoint, checks every file of the target, shows what will be
added, overwritten and removed, and asks once. Then it:

1. saves the current state as a `safety` checkpoint (`before-<label>`) and verifies it in full;
2. checks that no file to be replaced is in use or read-only, and that nothing changed since the plan;
3. writes each file beside its target, checks it and moves it into place; removals come last;
4. compares every live file with the checkpoint.

A problem in the first two leaves the folders untouched. A failure after that, Ctrl+C included, puts
back what was changed from the safety checkpoint and checks the result. If sk8r itself is killed or
the power goes, run `sk8r checkpoint switch <safety checkpoint>`, whose name was printed before the
first change.

A switch refuses to replace or remove hard-linked files and counts them in the plan. `--folder` can
exclude affected folders. `--allow-hard-links` accepts splitting the links. A later switch cannot rejoin them,
so apps may see changed files.

Only files your patterns cover are touched, and a file is removed only if the checkpoint's own
patterns covered it too. Folders left empty by a removal are removed. Links are neither followed nor
recreated. Without `--folder`, every folder in the checkpoint is switched. Exit 0 means the folders
match the checkpoint; 1 means not confirmed, stopped or put back. `--json` gives `state`:
`planned`, `unchanged`, `switched`, `stopped`, `restored` or `failed` (not fully put back).
Safety checkpoints are never removed automatically. After a switch `guard` still passes, because
the live files match a reliable checkpoint, though not the newest one.
