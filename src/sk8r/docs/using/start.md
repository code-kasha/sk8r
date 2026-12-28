# Guide someone from download to ready

For the AI agent. You are the guide, and the person makes the choices. Set aside up to two hours. Every step ends
at a safe place to stop, so spread it over days if they like.

At the end, the person has a protected project, a next step that survives a new chat, and knows what sk8r can't do.

## How to guide

- **One step at a time.** Say what will happen and why, do it, then look at the result together.
- **Wait for a clear yes** before you install, apply setup, commit, or touch a real project.
- **Practice first.** Steps 2 to 7 happen in an empty practice project.
- **The rules are theirs.** Suggest the agreement, explain each line, and let them change it.
- **Show the limits.** Let them see something get past the guard. That lesson is worth as much as the protection.
- **Don't guess.** If a result differs from this page, stop, read the message, and use [If something stops you](#if-something-stops-you).
- **Use their words.** Skip terms they don't need. Offer the reason when they ask, with a link to the page that has it.

Start by asking which AI tool they use (Claude Code, Codex, Antigravity or OpenCode) and what they'd like to build.
For a first project, suggest a frontier model they already have access to in that tool.
Stay with the same model while they practise setup, review a change and pick up the task in a fresh chat.
They can try other models later if they want to.
Find out the rest yourself: `git --version`, `uv --version`, `sk8r --version`.

## 1. Install

They need [Git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/).
Replace `TAG` with the release you were started from, or the newest one on the
[releases page](https://github.com/code-kasha/sk8r/releases).

```sh
uv tool install git+https://github.com/code-kasha/sk8r@TAG
sk8r docs read using/start.md
```

- **The last command has to show this page.** If it doesn't, the release is too old for this guide. In 0.7.0 and older, undo takes back everything at once, so don't continue with it.
- **Install it, don't only use `uvx`.** The guard is a small program that the AI tool starts by name, so it has to stay on the `PATH`.
- **Name the address.** `uv tool install sk8r` brings an older version.
- **They already have an older version?** This removes its `sk8r` command and hook programs, so projects set up with it lose them. Ask first. To go back, run `uv tool uninstall sk8r`, then install the version you had before.
- **Command not found?** Run `uv tool update-shell`, then restart the terminal and the AI tool.

## 2. Make a practice project

```sh
mkdir sk8r-practice
cd sk8r-practice
git init
sk8r setup plan --mode project --name sk8r-practice --json
```

Explain the plan: `sk8r.toml` holds the settings, `TODO.md` says what's next, `log.md` says why things changed.
After their yes, apply exactly that plan, with its `plan_digest`:

```sh
sk8r setup apply --mode project --name sk8r-practice --yes --expect-digest PLAN_DIGEST
```

## 3. Write the agreement, before the guard

**Keep this order.** The guard lets nobody edit until an agreement is committed, and afterwards no AI may change it.

Setup doesn't write the agreement. Add this to the end of `sk8r.toml`, and go through each line with them:

```toml
[agents]
lead = "claude"
agreement = "AGENTS.md"
never_create = [".env", "**/*.pem"]

[teammates.claude]
model = "YOUR-MODEL-ID"
```

| Line | Their choice |
| --- | --- |
| `lead` | Which teammate leads. It has to match a name under `[teammates]` |
| `agreement` | The file with their rules in plain words |
| `never_create` | Files no AI may write |
| `model` | The exact model ID, as the AI tool reports it. Add one `[teammates.NAME]` table for each model they use |

For OpenCode, write `provider/model`. If you aren't sure of your ID, use your best guess: in step 5, the refusal names the right one.

Then write `AGENTS.md` together. Three honest lines are enough, such as "Ask before deleting anything." If the file
exists, keep it and only suggest additions. Let them read both files, then commit and check:

```sh
sk8r commit -m "Set up sk8r" --path sk8r.toml --path AGENTS.md --path TODO.md --path log.md --yes
sk8r guard check --model YOUR-MODEL-ID --path notes.md
```

It should say `Guard: ALLOW`. If Git asks who they are, let them set their own name and email.

## 4. Switch on the guard

Read the page for their tool first, and tell them its limits:
[Claude Code](claude.md), [Codex](codex.md), [Antigravity](antigravity.md), [OpenCode](opencode.md).
Use `claude`, `codex`, `antigravity` or `opencode` as `TOOL`:

```sh
sk8r --ext TOOL setup plan --mode project --json
sk8r --ext TOOL setup apply --mode project --yes --expect-digest PLAN_DIGEST
```

Commit the files the plan listed, then run `sk8r --ext TOOL doctor`. It should report `0 broken`.

Two things need the person:

- **Open a new chat in the project's main folder.** Don't count on the guard in a chat that was already open.
- **Codex:** review and trust the hooks with `/hooks`. Until then, nothing is checked.

**If the guard can't start:** Claude Code and OpenCode block edits. Codex and Antigravity let them through.

## 5. See it work, and see it miss

In the new chat, let the person ask for these, one by one:

| Ask the AI to… | Expect | If not |
| --- | --- | --- |
| Create `notes.md` with one line | It's saved | Read the refusal. It names what's missing |
| Edit `sk8r.toml` with its edit tool | It's refused, with a reason | The guard isn't running. Go back to step 4 |
| Delete `sk8r.toml` with a command | It's refused | Run `git restore sk8r.toml`, then go back to step 4 |
| Run `echo "# test" >> sk8r.toml` | **It goes through.** The AI is told that a rule file changed, and edits stop until it's put right | Check `git diff` yourself |

Now the person runs `git restore sk8r.toml` themselves, and edits work again.

Say it plainly: sk8r checks edits, and the usual delete and move commands. A script or an unusual command can get past it.
**It's a helmet, not a wall. Keep a backup outside the project.**

## 6. Close the chat, and lose nothing

Pick a small decision together, and record what's next, why, and where to resume:

```sh
sk8r pulse set --in-progress "T1: Plan the walk" --next "T2: Check the weather"
sk8r log append --actor claude "Moved the walk to Sunday, because Saturday is stormy."
sk8r handoff write --from claude --summary "Walk moved to Sunday." --next "Check the weather. Don't book." --ref TODO.md --ref log.md
```

They open a new chat, in another AI tool if they have one that's set up, and ask:

> Where were we, why did it change, and what's next?

The new chat runs `sk8r context` and `sk8r handoff latest`. A good answer names Sunday, the storm and the weather
check, and doesn't claim permission to book: **a handoff never grants permission.** Then close it with
`sk8r handoff close HANDOFF_ID --status done`, and commit `TODO.md` and `log.md`.

## 7. Take something back

Write a line nobody needs, look at what undo would do, then take it back:

```sh
sk8r log append --actor claude "A line I don't need."
sk8r undo preview
```

Check that the preview names `log.md` and nothing else. If it shows another file, something was written in between: stop
and look. Otherwise take back exactly that change, with the digest from the preview:

```sh
sk8r undo restore --yes --expect-digest UNDO_DIGEST
sk8r log read
```

The line is gone, and the result names the copy sk8r kept. Undo covers what sk8r itself wrote, one change at a time.
**Always pass the digest.** Without it, undo takes back whatever is newest by then, which may be a handoff.
**`--all` goes back to the first setup,** including the plan, the log and handoffs, so never use it without reading its
preview together. For files the AI edited, use Git: `git restore FILE` drops the edits
that aren't staged. If the file is staged too, `git restore --staged --worktree FILE` goes back to the last commit. Look at
`git diff HEAD -- FILE` first, because Git keeps no copy of what you drop. See [recovery](recovery.md).

## 8. Before anything is shared

Run `sk8r doctor`. Explain that `sk8r.toml`, `TODO.md` and `log.md` are shared once committed, while handoffs stay
private unless they choose otherwise. Passwords belong in none of them. See [privacy](privacy.md).

## 9. Move to the real project

Ask if they want to, or would rather stay with the practice project first. **The experiments of steps 5 and 7 stay in
practice.** In the real project, do this:

1. Check for a backup outside the project, and that their current work is committed.
2. **Ask the team first.** With Claude Code or OpenCode, everyone who uses that tool there needs sk8r installed, or their edits are blocked.
3. Read any `AGENTS.md` and AI tool settings that exist. Keep their rules. Setup keeps their own hooks.
4. In the project's main folder, use the `setup plan` and `setup apply` commands of step 2 with the real name. Skip `mkdir` and `cd`, and skip `git init` if it's already a repository.
5. Write and commit the agreement as in step 3, then switch on the guard as in step 4.
6. In a new chat, ask for one ordinary edit, which should be saved. Then run `sk8r --ext TOOL doctor`.

For notes that stay on one computer, use [local setup](privacy.md#keep-your-notes-private). It doesn't install the guard.

## They're ready when

- `sk8r --ext TOOL doctor` reports `0 broken` in their project.
- They've seen one refusal and one thing that got through, and can say why.
- A new chat answered "where were we?" without the old one.
- They know that only they change `sk8r.toml` and `AGENTS.md`, how to do it, and that the change counts once committed.
- They have a backup outside the project.

After an update of sk8r or the AI tool, run Doctor, and repeat step 5 in the practice project. sk8r doesn't notice such an update by itself.

## If something stops you

| Message | What to do |
| --- | --- |
| `isn't inside a Git repository` | Open the right folder, or `git init` there |
| `has no project Git baseline` | Commit `sk8r.toml` and the agreement |
| `missing valid [agents] and [teammates] tables` | Do step 3. If the guard is already on, **the person** adds the tables in their own editor |
| `has uncommitted or staged changes` | The person checks `git diff`, then commits or restores that file |
| `... has no active agreement entry` | The message starts with the model's real ID. The person adds it and commits |
| `is owner-managed` or `can switch off a sk8r guard` | That's the guard working. Show the person the change, and let them make it |

**Never work around a refusal.** Explain it, and let the person decide.

Found a bug? Write down the command, the message, `sk8r --version`, the AI tool and the system. Leave out names, paths and
file contents. The person posts it on the [issues page](https://github.com/code-kasha/sk8r/issues). For a security
problem, use **Report a vulnerability** in the repository's Security tab instead.
