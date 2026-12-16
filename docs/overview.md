# What's next across your projects?

Do you keep your projects in one folder? Open a chat there and ask **"What's next?"**, or run `sk8r status` yourself. You see every project's next
step, and how much is open in each.

```text
What's next? 3 projects in C:\projects

recipes      2 items · Next: Add the search page
travel-blog  1 item  · Next: Choose the photos · handoff: 2 left
notes

Not in your map: garden
```

Here, recipes has a next step and one task in progress. Someone left a handoff in travel-blog. `notes` is [private](#keep-a-project-private), so you see
only its name. `garden` isn't in your [map](#choose-what-you-see) yet.

It only reads. Nothing in your projects changes.

## Set it up

1. **Give each project a Pulse.** The list shows projects that have one. `sk8r pack init` adds it, and [The Pulse](pulse.md#set-up-a-pulse) explains how.
2. **Run `sk8r status` in the folder above them.** You don't need a map to start.
3. **Tell your AI about it.** Add this line to the `AGENTS.md` in that folder:

   ```text
   For "what's next?", run `sk8r status`.
   ```

When you've chosen what to work on, open a chat in that project and ask "What's next?" again. There you get the whole picture.

## Where you ask matters

| Where you are | What `sk8r status` shows |
|---|---|
| In a project that uses sk8r | That project, as always |
| In a folder with a map, or anywhere below it that isn't a Git project | The projects in the nearest map and that workspace's tracked handoffs |
| In a folder without a map | The projects directly inside it |
| Anywhere else | "You haven't sk8'd this project, so this doesn't make sense here.", where you are, and the nearest project or workspace above, if there is one |

To ask from somewhere else, add `--project` and the folder: `sk8r status --project C:\projects`.

## What counts as an item

- The next step counts as one, also when none is set. Then you see `Next: (none)`.
- Each task in progress counts as one.
- Each open one-off job counts as one.

What's left in a project's `HANDOFF.md` is shown beside the number, but not counted. `handoff: read it` means the handoff isn't a list.

## Follow tracked handoffs

After you [track a handoff](workspace-handoffs.md#track-it-in-the-workspace), run `sk8r status` from that workspace. A tracked handoff can show up even if its project has no Pulse.

```text
Handoffs
[ ] travel-blog  1 of 2 left · 2026-12-15 · Prepare the photo review
[x] recipes  0 of 1 left · 2026-12-15 · Check the search copy
```

The checkmark means every original issue has a `done` or `dropped` status and a result. Reopening an issue clears the checkmark.
If `HANDOFF.md` is missing, has a different ID, can't be read or has lost an original issue, you'll see `?` for the number left and a short explanation.

Private projects and their aliases are left out of Handoffs. So are parked and archived projects and projects removed from the map.
Run `sk8r status --project C:\projects` from elsewhere to read that workspace's handoffs.

## Choose what you see

Without a map, you get every project directly inside the folder, by name. A map lets you choose the order, leave projects out and include ones that are
deeper down. It's a file you write yourself: `.workspace/workspace.toml`, in the folder above your projects.

```toml
[projects.recipes]
path = "recipes"

[projects.travel-blog]
path = "websites/travel-blog"

[projects.notes]
path = "notes"
note = "private: name only"

[projects.old-site]
path = "old-site"
state = "archived"
```

- **`path`** starts from the folder that holds `.workspace`.
- **`state`**: `"parked"` and `"archived"` leave a project out.
- **`name`** is optional. Without it, you see the word after `projects.`.

A project that has a Pulse and sits right beside a listed one, but isn't in the map, is named at the end. To stop that, add it to the map as `"archived"`.

[sk8r-guard](guard.md) reads the same map. A folder you list there counts as a project for the guard too.

### Keep a project private

Start its `note` with `private:`. The list then shows its name and nothing else, because an AI may be the one reading.

This limits what workspace status shows. An AI that can open the folder can still read the files in it. If even the name is too much, use
`state = "archived"`.

## If something looks wrong

| What you see | Why | What to do |
|---|---|---|
| A project is missing | It has no Pulse, or it's parked or archived. Without a map, it may be deeper down | [Set up a Pulse](pulse.md#set-up-a-pulse), or add it to the map |
| A short reason instead of the next step | That project can't be read, for example because its folder has moved. The others still show | Correct its `path`, or run `sk8r status` inside it |
| `cannot read workspace map` | The map has a mistake | Correct the file it names |

## Reference

**Which plan is read:** the working files when the project is on its records branch, otherwise the plan committed on that branch. Links to folders and linked
Git worktrees are skipped when sk8r looks for projects by itself.

**In Codex on Windows:** Codex runs commands as its own Windows account, and Git doesn't read a project that another account owns. For this list, sk8r tells Git to
trust each project while it reads it. Your Git settings don't change, and Git's check stays on for everything else.

A folder with a map can be a Git repository itself, with the map at its root. If it also has a `sk8r.toml`, it's a project, and you get its own status.

**`sk8r status --json`** gives one object:

| Field | What it holds |
|---|---|
| `overview_version` | `1` |
| `folder`, `map` | The folder, and the path of the map or `null` |
| `projects` | One entry per project: `name`, `path`, `items`, `next`, `handoff`. `next` and `handoff` can be `null` |
| `not_in_map` | Names of projects that aren't in the map |
| `handoffs` | One entry per visible tracked handoff. An empty list means there are none to show |
| `handoffs_error` | A message if the workspace handoff record couldn't be read, or `null` |

Each `handoffs` entry has `name`, `given` (the date in `YYYY-MM-DD` form), `reason`, `total` (the original issue count), `left`, `settled` and `error`.
`left` is `null` when progress is unavailable. Then `settled` is `false` and `error` explains why. Otherwise `error` is `null`.

A project that can't be read has `name`, `path` and `error`. A private one has only `name` and `"private": true`. Inside a project, `--json` gives
[that project's status](briefing.md#project-status), as before.
