# Everyday projects

A trip, a job search, a book or a game setup has the same problem as a codebase: every new AI
chat starts cold. sk8r gives such a project a briefing, a plan and a dated log, so the next chat picks
up where the last one stopped. Most projects need nothing more.

If your notes live in the project folder, start with [the simple version](#the-simple-version-notes-only).
If your project uses files elsewhere, such as game saves or a manuscript, [add checkpoints](#add-folders-and-checkpoints)
for those folders. You can also [make a local copy of a list to share](#share-a-list).

New to sk8r? [Start here](start.md) explains how to install it and set up a project through a chat.
[Your first try](first-try.md) shows the difference in ten minutes with a made-up example.

Every key and command is in
[the reference](records-reference.md#projects-that-are-not-code-sk8r-pack-init---general).

## The simple version: notes only

1. **Set it up** in a new folder. Run `git init` once to start its history, then preview the setup.

   ```text
   git init
   sk8r pack init --general --dry-run
   sk8r pack init --general
   ```

   The second command asks which model is the project's **master**, the one that owns the plan. With
   `--yes` it doesn't ask, so name it: `sk8r pack init --general --master claude-opus-5-5 --yes`. In a
   chat, the AI asks you and passes your answer. You can also type another name, such as a local model's; see
   [the reference](records-reference.md#the-master-model-and-the-other-models).

   This creates the briefing (`docs/context-pack.md`), `TODO.md`, `log.md`, a small `sk8r.toml`, the
   instructions in `AGENTS.md`, and a `CLAUDE.md` that loads them for Claude. Existing files are kept,
   and `sk8r undo` reverses it.

2. **Fill in the briefing and the plan,** or let the chat ask you and do it. For a trip:

   ```markdown
   ## Current state

   Lisbon, 10 to 13 April. Budget $1,200 for everything; $650 is spent on flights and the stay.

   ## Next step

   Day 1, Alfama and the castle. Done when the review and the day's expenses are written down.
   ```

   Then commit. Run `sk8r pack` to update the progress in the briefing and commit that update.
   At any point after the first commit, `sk8r status` shows the plan's progress.

3. **Work in chats.** Ask "What's next?" in a new one. At the end, ask it to wrap up: add a log entry,
   update the briefing and the plan, run `sk8r pack` and commit. What isn't written down, the next chat
   doesn't know.

That is all a trip, a course or a big decision needs.

## A full example: a trip

A made-up trip with a budget of $1,200. It starts with the money and ends with a report. sk8r creates
the plan, the briefing and the log; the chat adds three files of its own as the trip goes on:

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
| **A game setup** | "Try a stealth build." | Your mods, saves, builds and the last good backup |

This works as long as it is written down. End each chat with "Wrap up", as in the
[four habits](start.md#four-habits-that-make-it-work).

The rest of this page is for projects with important files elsewhere.

## The rule: back up first

Nothing replaces a live file until a reliable copy of the current state exists. *Reliable* means
every file was copied, read back and matched its checksum. A backup with a locked or missing file
does not count.

sk8r enforces this in its own `switch`. For everything else (you, an AI agent, a script),
`sk8r checkpoint guard` answers the question "is it safe to change these folders now?" with its exit
code: 0 for yes, 1 for no. It cannot stop a program that does not ask.

## Add folders and checkpoints

A commit saves the plan and notes in Git. A checkpoint copies the files in the outside folders you name.
Ask your chat to help you set up the paths and show you what will be copied.

1. **Name the folders** that matter in `sk8r.toml`, with patterns that leave out what you can
   download again:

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

   Use `base` when the path starts inside a known folder such as Documents. See the available bases in the
   [checkpoint reference](checkpoint-reference.md#folders-outside-the-project-and-checkpoints-sk8r-checkpoint).
   A folder over its `max_size` (2 GB unless you set it) is refused, never cut short.

2. **Save the first checkpoint.** Close the programs that use the folders, then:

   ```text
   sk8r checkpoint save baseline --dry-run
   sk8r checkpoint save baseline --yes
   sk8r checkpoint guard
   ```

   ```text
   Protection: protected (2026-12-03T06:57:03Z); current state saved
   ```

Commit the notes and `sk8r.toml`. Checkpoints stay outside the repository; they are private copies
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

  The plan lists what will be added, overwritten and removed. sk8r saves and verifies the current
  state as a *safety* checkpoint, makes the change, checks every file, and prints how to go back:

  ```text
  Switched: every file matches 20261203T065703Z-draft-1.
  To go back: sk8r checkpoint switch 20261203T065705Z-before-draft-1
  ```

  If a step fails, sk8r puts the previous state back.
- **At the end of a session:** add a log entry, update the briefing, run `sk8r pack` and commit.

## Share a list

List the project files to export, then preview and create a local copy:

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

## Advanced example: a modded Cyberpunk 2077

Nothing in sk8r is made for games. This was simply the first real trial, on Windows 11 in December
2026. Details and limits are in [the result](../results/cyberpunk-2077.md).

- **Folders:** saves, game settings, the mod manager's data, its staging folder, and the deployed
  mod files without the game install.
- **Checkpoint:** 6,242 files (1.48 GB) in five folders, every file verified.
- **Switch and back:** the saves went to an older checkpoint (12 files replaced, 9 removed) and
  straight back. All 84 files had their original checksums, and the saves loaded in the game.
- **Shared list:** 112 mods with versions and source links. The owner published the collection
  themselves, in their own mod manager.

**What it taught us: mod managers use hard links.** Vortex deploys a mod by giving one file two
names, one in its staging folder and one in the game. Replacing one name splits the pair, so
`sk8r checkpoint switch` refuses hard-linked files unless you pass `--allow-hard-links`. Use checkpoints of such
folders as backups and change mods with the manager's own profiles; switch folders such as saves and
settings with sk8r.

## Limits

- `sk8r checkpoint switch` needs the programs that use the folders to be closed. It stops if a file is in use.
- Checkpoints are full copies. Large folders take time and space, and sk8r never deletes old
  checkpoints, including safety ones. Remove the ones you don't need yourself.
- Links inside a folder are recorded, not followed or recreated.
- sk8r does not understand save formats, mod lists or databases. It copies and compares files; only
  the program itself can show that a restored state works.
- Switching has been tried on real data only on Windows, and only for saves. Linux is covered by the
  test suite.
