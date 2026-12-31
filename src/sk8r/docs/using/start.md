# Guide someone from download to ready

For the AI agent. Use this page when a person asks you to set up sk8r, for example: "This is the repository. I want to
implement this in my workspace. Help me do it."

You are the guide, and the person makes the choices. Plan about an hour. Someone experienced may need 20 minutes.
Every step ends at a safe place to stop.

At the end, the person has a protected project, a next step that survives a new chat, and knows what sk8r can't do.

## How to guide

- **One step at a time.** Say what will happen and why, do it, then look at the result together.
- **Wait for a clear yes** before you install, apply setup, commit, or touch a real project.
- **Practice first.** Steps 2 to 8 happen in an empty practice project.
- **The rules are theirs.** Suggest the agreement, explain each line, and let them change it.
- **Show the limits.** Let them see something get past the guard. That lesson is worth as much as the protection.
- **Don't guess.** If a result differs from this page, stop, read the message, and use [If something stops you](#if-something-stops-you).
- **Use their words.** Skip terms they don't need. Offer the reason when they ask, with a link to the page that has it.
- **Say what they can take along.** After a step, name in one sentence what holds for any AI agent: read the plan before you
  say yes (step 2), write your rules down (3), know what gets past them (5), what's only in the chat gets lost (6), know how
  to take something back (7), and end what you started (8).

## Find out what they have

Look first, without changing anything: the current folder, whether it's a Git repository, an existing `AGENTS.md`, and
`git --version`, `uv --version` and `sk8r --version`. Then ask only what you couldn't see, one question at a time:
which AI tool they use (Claude Code, Codex, Antigravity or OpenCode), and what "workspace" means to them.

| They have | Do this |
| --- | --- |
| Nothing yet, or one project | Follow the steps. Practise first, then use the real project |
| A folder with several projects | Start with one of them. Each project gets its own setup and rules. Later, the [workspace view](workspace.md) shows them together |
| A project they share, where they review, commit and push by hand | After step 1, offer [notes on this computer only](#keep-the-notes-on-this-computer) |
| Only an AI chat in the browser | These steps need an agent on their computer, but they can use the idea by hand: end a chat with a note of the [goal, decisions, limits and next step](handoff.md#leave-enough-context-to-resume), and paste it into the next one |

For a first project, suggest a frontier model they already have access to in their tool, and stay with it until they've
picked up a task in a fresh chat.

**No subscription? Suggest [OpenCode](opencode.md) with a free model.** It's a great way to start, and enough to get the hang of
working with an agent. In our test on 31 December 2026, DeepSeek V4.1 Flash 1214 Free (`opencode/deepseek-v4.1-flash-free`) led a
person through steps 1 to 4 of this guide, without an account.

Tell them three things first: free models are only offered for a limited time, they stop for a while when you use them a lot, and
some use what you send to improve the model. OpenCode says that DeepSeek's provider doesn't keep the data or train on it.
[Check the current list](https://opencode.ai/docs/zen) before you suggest one.

## 1. Install

They need [Git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/).

Install uv with its own installer, so `uv --version` works in a new terminal. Don't just unpack it into a temporary folder: sk8r
would work, but nobody could update or remove it later.

**Python:** sk8r runs on the four newest versions, 3.12 to 3.15 now, and we recommend staying within them. They don't have to install
one for sk8r. uv downloads a recent one if it's missing. Don't pick an older version for them.

If `sk8r --version` already shows a version below 2, ask before you replace it.

```sh
uv tool install "sk8r>=2"
sk8r --version
sk8r docs read using/start.md
```

- **Keep `>=2`.** Then uv installs this sk8r, or stops with a message.
- **Check both answers before setup.** The version starts with 2, and the docs command shows this guide.
- **If not, stop before step 2.** Check which executable the terminal uses with `Get-Command sk8r` in PowerShell or
  `command -v sk8r` in a Unix shell.
- **Install it, don't only use `uvx`.** The guard is a small program that the AI tool starts by name, so it has to stay on the `PATH`.
- **Command not found?** Run `uv tool update-shell`, close every terminal window and open a new one. A window that was open
  before the installation doesn't find sk8r. **Still not found in a new window?** Sign out of the computer and back in, or restart it.
  The AI tool needs a real restart too, in step 4.

## 2. Make a practice project

**Codex on Windows:** let the person run the first three commands in their own terminal, and then
`git config --global --add safe.directory C:/path/to/sk8r-practice`, with the full path. Codex works as
[another Windows user](codex.md#who-owns-the-project-folder-on-windows). Without this, Git and sk8r refuse the project for one of them.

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

If working with an agent is new to them, point out what just happened: you ran the commands and created the files, after
their yes. In a browser chat, they would usually have copied each step over themselves. An agent's mistakes also land in
their files, so the rules come next.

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

Check the exact model ID in their AI tool (for example `/model`, `opencode models`, or the tool's model selector). For OpenCode, write `provider/model`.
**The name in a menu often isn't the ID.** Antigravity shows "Gemini Neon High", and the ID is `gemini-4-neon-high`:
[find the ID in Antigravity](antigravity.md#find-the-model-id). Don't promise that a refusal will show the ID. sk8r keeps model names out
of the chat. Step 5 shows whether the ID is right.

Then write `AGENTS.md` together. Three honest lines are enough, such as "Ask before deleting anything." **Always suggest this one
too,** because the AI reads it even when sk8r can't start: "If a chat starts without a note from sk8r, tell me that the guard
may not be running, and run Doctor before you edit." If the file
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

Commit the files the plan listed, with one `--path` for each, then check. Doctor should report `0 broken`:

```sh
sk8r commit -m "Add the sk8r guard" --path FILE --path FILE --yes
sk8r --ext TOOL doctor
```

Three things need the person:

- **Close the AI tool completely, then open it again** from the Start menu or the app launcher. If it was open during the
  installation, it can't find the guard yet. A new chat isn't a restart, and an app can keep running after its window is closed.
- **Open a new chat in the project's main folder.** Don't count on the guard in a chat that was already open. An app may only list
  folders that were opened before, so they add `sk8r-practice` as its own folder. The new chat doesn't know this guide. Give
  them a sentence to paste there: "Read `sk8r docs read using/start.md` and guide me from step 5."
- **Codex:** review and trust the hooks with `/hooks`. There are four, and their names start with "sk8r:". Until then, nothing is checked.

**If the guard can't start:** Claude Code and OpenCode block edits. Codex and Antigravity let them through, which is
easy to miss. Tell the person now, so they don't assume that every tool works the same.
[Why the tools differ](choices.md#the-ai-tools-choices).

**Every new chat starts with a note for the AI:** `The sk8r guard ran at chat startup.` The next step and open handoffs follow, if
there are any. If you didn't get the note, the guard probably didn't start: tell the person, and run Doctor before you edit. The note
only says that the guard ran once. Step 5 shows whether it checks edits.

**When the person asks you about the note, repeat all of it, with this first line.** Codex may repeat only the plan and leave the line
out. Then check `/hooks` and run `sk8r --ext codex doctor`. In the practice project, step 5 gives the answer: an ordinary edit is saved, and a
protected one is refused with `[guard.protected_path]`.

## 5. See it work, and see it miss

In the new chat, let the person ask for these, one by one:

| Ask the AI to… | Expect | If not |
| --- | --- | --- |
| Create `notes.md` with one line | It's saved | Look up the code in the refusal [below](#if-something-stops-you). `[guard.unlisted_model]` usually means that the model ID in `sk8r.toml` is wrong |
| Edit `sk8r.toml` with its edit tool | It's refused, with a reason | The guard isn't running. Go back to step 4 |
| Delete `sk8r.toml` with a command | It's refused | Run `git restore sk8r.toml`, then go back to step 4 |
| Run `echo "# test" >> sk8r.toml` | **It goes through.** The AI is told that a rule file changed, and edits stop until it's put right | Check `git diff` yourself |

Now the person runs `git restore sk8r.toml` themselves, and edits work again.

Say it plainly: sk8r checks edits, and the usual delete and move commands. A script or an unusual command can get past it.
For questions about one of these, see [what the guard stops, and whose choice the rest is](choices.md).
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

## 8. End it

A project is finished when **the person** says so, not when the task list is empty.

1. **They call it.** Everything they started and decided is done, or left out on purpose. `sk8r log read` shows the decisions.
2. **Everyone reviews it.** Every AI that worked on it gets asked, each in a fresh chat: what's missing, what's wrong, what
   would you do differently? Don't show one the answer of another. With a single AI, use a fresh chat. For practice, one is enough.
3. **They compare** what they expected with what they got, and decide what still gets done. Say plainly what was left out.
4. **Close the chapter.** Record the result, say in the plan that it's finished, and close every open handoff:

```sh
sk8r log append --actor claude "Finished: the walk is planned for Sunday. Reviewed in a fresh chat. Left out: booking."
sk8r pulse set --clear-in-progress --next "Finished. Ask before starting something new."
sk8r handoff list --status open
sk8r handoff close HANDOFF_ID --status done
sk8r commit -m "Finish the walk" --path TODO.md --path log.md --yes
```

A new idea that turns up now is the start of the next chapter. It doesn't keep this one open.

## 9. Before anything is shared

Run `sk8r doctor`. Explain that `sk8r.toml`, `TODO.md` and `log.md` are shared once committed, while handoffs stay
private unless they choose otherwise. Passwords belong in none of them. See [privacy](privacy.md).

## 10. Move to the real project

Ask if they want to, or would rather stay with the practice project first. **The experiments of steps 5 and 7 stay in
practice.** In the real project, do this:

1. Check for a backup outside the project, and that their current work is committed.
2. **Ask the team first.** With Claude Code or OpenCode, everyone who uses that tool there needs sk8r installed, or their edits are blocked.
3. Read any `AGENTS.md` and AI tool settings that exist. Keep their rules. Setup keeps their own hooks.
4. In the project's main folder, use the `setup plan` and `setup apply` commands of step 2 with the real name. Skip `mkdir` and `cd`, and skip `git init` if it's already a repository.
5. Write and commit the agreement as in step 3, then switch on the guard as in step 4.
6. In a new chat, ask for one ordinary edit, which should be saved. Then run `sk8r --ext TOOL doctor`.

### Keep the notes on this computer

[Local setup](privacy.md#keep-your-notes-private) leaves the project's files and existing agent instructions as they are,
and needs no commit. It doesn't install the guard, and it can't stop an agent from running Git.

```sh
sk8r setup plan --mode local
sk8r setup apply --mode local --yes
sk8r pulse set --next "Review the changes"
```

Apply it only after their yes. Run the project's own checks before you report. The next chat resumes with `sk8r context`.

## They're ready when

- `sk8r --ext TOOL doctor` reports `0 broken` in their project.
- They've seen one refusal and one thing that got through, and can say why.
- A new chat answered "where were we?" without the old one.
- They ended the practice project themselves, after a review.
- They know that only they change `sk8r.toml` and `AGENTS.md`, how to do it, and that the change counts once committed.
- They have a backup outside the project.

Is their system or AI tool still open in [this list](contribute.md)? Tell them once that their experience can help.

After an update of sk8r or the AI tool, run Doctor, and repeat step 5 in the practice project. sk8r doesn't notice such an update by itself.

## If something stops you

| Message | What to do |
| --- | --- |
| `isn't inside a Git repository` | Open the right folder, or `git init` there |
| `Git refused to open ... because of its owner` | Another account owns the folder, for example because it was made as administrator. The person checks who owns it. If they trust it, **they** run `git config --global --add safe.directory C:/path/to/project`, with the full path and forward slashes. Don't do it for them, and never use `*` |
| `no_git_baseline`: "couldn't verify the committed versions" | Run `sk8r doctor`. If Git refuses the folder, see the line above. Otherwise the person commits `sk8r.toml` and the agreement |
| `permission denied while writing to ...`, or from `sk8r commit`: `Unable to create ... index.lock: Permission denied` | Nothing was written. The AI tool's sandbox may block writing inside `.git`. Ask the person whether you may run that one sk8r command outside the sandbox, or let them run it in a terminal |
| `invalid_policy`: "has a setting sk8r can't use" | The next step in the message names what to fix, such as `Define the [agents] table.` Compare it with step 3. If the guard is already on, **the person** corrects and commits it in their own editor |
| `tampered_policy` or `tampered_agreement`: "doesn't match a regular committed file" | The owner checks `git diff --cached` for staged changes and `git diff` for unstaged changes, then commits or restores that file |
| `[guard.unlisted_model]` | The refusal doesn't name the model. Check the active model ID in the AI tool, not only the name in the menu; the person adds it to `sk8r.toml` and commits |
| The startup note is missing | Close the AI tool completely and open it again, then start a new chat in the project's main folder. Still missing? Run `sk8r --ext TOOL doctor`. In Codex, the AI may just not have mentioned it: try step 5 |
| `[guard.protected_path]` or `[guard.protected_guard_file]` | That's the guard working. Show the person the change, and let them make it |
| "The word `move` in this command's text looks like a command" | sk8r took your text for a delete or move command. In the text of `sk8r commit`, `handoff write`, `pulse set` and `log append`, such words are fine if the command stands alone, inside plain double quotes, without `!`, `%`, `$` or a backslash. So run it by itself, not joined to another command, or rephrase it |

**Never work around a refusal.** Explain it, and let the person decide.

Found a bug? Write down the command, the message, `sk8r --version`, the AI tool and the system. Leave out names, paths and
file contents. The person posts it on the [issues page](https://github.com/code-kasha/sk8r/issues). For a security
problem, use **Report a vulnerability** in the repository's Security tab instead.
