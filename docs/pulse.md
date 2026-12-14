# The Pulse: your project has a heartbeat

**Fresh chat? Switched models? No sweat. With sk8r, every beat stays in sync.**

Your beat lives right alongside your work, so your tools naturally follow its lead.

A new chat can pick up a finished task if the plan still calls it next. The Pulse puts the current work and the
next decision in one short section near the top of your plan. You can see it in the plan, at the start of the
generated briefing or by asking your agent to run `sk8r pulse`.

**You read the Pulse. Your agent keeps the pace.**
Your agent updates it with `sk8r pulse`. You don't edit it by hand.

## What you see

- **In progress** lists open tasks with a branch claim. Each line has the task, its owner, branch, Git state and
  plan location. A branch with no work of its own is **not started**. A branch with its own commits is **in
  progress**. After a merge into its phase branch, a task can show **ready to merge** until the lead ticks it
  in the plan.
- **Next** is one line naming the next piece of work or a decision you're waiting to make.
- **One-offs** are jobs without their own place in the plan, such as a release or a backup. Completing one moves
  it to **Completed one-offs** in the plan.

| State | What it means | What to do |
|---|---|---|
| Beating 💓 | There are claimed tasks and the Pulse is current. | Carry on with the work. |
| Resting 💤 | There are no claimed tasks and Next is set. | Pick up the work or decision in Next. |
| Skipped a beat 💔 | The in-progress list is behind the plan or Git. | Ask your agent to run `sk8r pack` on the records branch. |
| Flatlined 📉 | The section or Next is missing, or the Pulse still names finished work. | Ask your agent to read the reason and update the Pulse before starting another task. |

## From one task to the next

1. At the start of a chat, ask your agent to read the Pulse and the plan. Decide together what to pick up.
2. For a branch-based task, have the lead record the claim before starting the step. Refresh the Pulse as
   the claims and branches change.
3. When you accept the work, have the lead tick the task and remove its branch claim. Ask the agent to set
   Next to the work or decision you agreed on. For a one-off, ask it to mark the one-off done instead.
4. Review the plan and refreshed briefing before the records commit. The next chat can pick up from there.

**Keep the beat. Don't let your project flatline.**

## When sk8r stops you

`sk8r step new` checks the committed plan on the records branch. A flatlined Pulse stops the command even
with `--yes`. When the in-progress list is merely behind, the command can proceed and tells you to run
`sk8r pack` to refresh it. `sk8r step check` reports a flatlined Pulse during review.

If you installed the current pre-commit hook, Git can refuse a commit with staged record changes on the
records branch when the staged Pulse is flatlined. On that branch the hook can also refresh and stage an
out-of-date in-progress list, even on a commit that initially contains only code. For a flatlined Pulse
and a commit with no staged record changes, the hook lets the commit proceed and skips the briefing refresh.
See [what the hook uses](briefing.md#what-the-hook-uses).

| What you see | What to ask your agent to do |
|---|---|
| Next is missing or names a finished task. | Set a one-line Next with `sk8r pulse next "<text>"`. |
| A finished task is still listed under In progress. | Check the task in the plan, then run `sk8r pulse next "<text>"` with the agreed Next to rebuild the list. |
| A ticked one-off is still listed under One-offs. | Run `sk8r pulse done <id>` to archive it. If someone ticked it by hand, first restore the generated entry to its unticked form. |
| The Pulse section is missing. | Run `sk8r pulse next "<text>"` to create it. If the plan file itself is missing, restore the plan first. |
| The Pulse was edited by hand. | Review the edit. Restore the generated block or correct and accept the edit with `sk8r pulse adopt`. |

On the records branch, review the repair and stage the root plan again before retrying a refused commit.
Commit the repair before retrying `sk8r step new`, which reads the committed plan.

## Set up a Pulse

`sk8r pack init --dry-run` previews the Pulse along with the briefing. Approving `sk8r pack init` normally
adds the section to the plan and sets `[plan] pulse = "Pulse"` in `sk8r.toml`. Review the starter Next and
ask your agent to replace it with your real next step. In a new repository, review and commit the setup files
before running `sk8r pulse`. Use `sk8r pack init --no-pulse` to skip setting it up.

### Add a Pulse to an existing project

On the records branch, ask your agent to preview `sk8r pack init --dry-run`. Approve the setup if the preview
looks right, then ask it to set Next, run `sk8r pack` and show you the changes before committing.

You can also ask your agent to add the [setting below](#settings) and run `sk8r pulse next "<text>"` in a
project with an existing root plan. If that plan already has a handwritten `## Pulse` section, choose a
different heading for the generated section. Setup preserves the existing heading.

## Worked example

You maintain a small website. You've just approved a navigation change, and the next decision is whether to
add a search page. Ask your agent to close the navigation task in the plan, record the decision in Next and
add a one-off backup before release.

```text
sk8r pulse next "Decide whether to add a search page"
sk8r pulse add "Back up the website before release"
sk8r pulse
```

With no other claimed work, the Pulse says `resting`. If the backup got ID `o1`, your agent runs
`sk8r pulse done o1` once the backup is complete. A fresh chat sees the search-page decision in Next,
and the completed backup remains in the plan's archive.

## Reference

### `sk8r pulse`

| Command | What it does |
|---|---|
| `sk8r pulse` | Reads the Pulse and shows its state, entries and warnings. |
| `sk8r pulse --json` | Reads the Pulse as JSON. This flag applies to the read command. |
| `sk8r pulse next "<text>"` | Sets Next to one non-empty line. It refuses a finished task and creates a missing section in an existing plan. |
| `sk8r pulse add "<text>" [--to <teammate>]` | Adds a one-line one-off with the next ID, such as `o1`. `--to` takes an active teammate's identifier from `sk8r team`. |
| `sk8r pulse done <id>` | Ticks an active one-off and moves it to the archive. |
| `sk8r pulse adopt` | Accepts a reviewed hand edit. The generated layout and both markers must be intact, one-off IDs must be unique positive numbers, and the result must pass checks B and C. |

Use `--project PATH` with any form to select a folder inside the repository. Reads use the working files on the
records branch and the committed records from other branches. Edits require the records branch. They leave
changes unstaged and record them for `sk8r undo`.

### Settings

```toml
[plan]
pulse = "Pulse"
```

The value is the level-two heading text in the first file listed by `[project] plan`. A single path works
as before. With a list such as `plan = ["TODO.md", "todos/site.md"]`, the Pulse goes in `TODO.md` and
draws from both files. An absent `[plan] pulse` disables the feature. `sk8r pack init --no-pulse` skips
setup for that run and keeps any existing Pulse setting. Eligible terminal output uses emoji unless
`NO_COLOR` is set or `TERM` is `dumb`.

### Checks and warning codes

| Check | Rule | Warning on failure |
|---|---|---|
| A | In progress matches the plan and Git. | `pulse-skipped` when B and C pass. |
| B | Finished tasks are absent from In progress and Next. Completed one-offs are archived. | `pulse-flatlined` |
| C | The section exists and Next has text. | `pulse-flatlined` |

The block's fingerprint detects direct edits and reports `pulse-edited` alongside any state warning.
Automatic refreshes leave an edited block alone. The installed pre-commit wrapper propagates exit code
`4` from `sk8r pack --hook` for a flatlined records commit. Git commands that bypass hooks also bypass
this check. Committed records are still checked by `sk8r step new` and reported by `sk8r status`.

### JSON output

Example `sk8r pulse --json` output:

```json
{
  "state": "resting",
  "reasons": [],
  "in_progress": 0,
  "next": "Decide whether to add a search page",
  "in_progress_entries": [],
  "one_offs": [
    {"id": "o1", "text": "Back up the website before release", "assigned_to": null, "done": false}
  ]
}
```

`state` is `beating`, `resting`, `skipped` or `flatlined`. Each reason has `code`, `line` and
`message`. The line is the Pulse heading's line number or `null` when the heading is missing. `next`
can be `null`. `in_progress` is the current count from the claims. `in_progress_entries` contains the
lines saved in the plan, which may be behind. `one_offs` contains active entries only.

`sk8r status --json` adds a `pulse` object with `state`, `reasons`, `in_progress` and `next`.
`status_version` stays at 1. A project without a Pulse omits the status field and returns
`null` from `sk8r pulse --json`.

### Chat-start hook

To give a fresh chat the Pulse as it starts, install the
[Claude Code or Codex context hooks](briefing.md#turn-it-on-or-off). This is called **jack in**.
On `startup`, the `SessionStart` hook sends the Pulse line in
`hookSpecificOutput.additionalContext`. A flatlined Pulse also emits a `systemMessage` asking the
agent to update it before starting work.

The hook also checks the project's working `HANDOFF.md`, even in a project without a Pulse or a plan.
It puts the handoff after the Pulse when both are available. It names up to five issues left, or asks
the chat to read a plain handoff. An empty, settled or unreadable handoff adds nothing to the chat.
See [how a planning chat writes the handoff](guard.md#a-chat-above-your-projects).

After compaction, the same hook asks the chat to re-read the Pulse, the plan and the last log entries before
going on. It includes the Pulse line if one is available. If you installed the hook with sk8r 1.7.0,
[run the install command again](briefing.md#turn-it-on-or-off) to add the compaction reminder.
