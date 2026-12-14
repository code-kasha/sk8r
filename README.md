<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/code-kasha/sk8r/main/assets/brand/logo-light.png">
    <img alt="sk8r" src="https://raw.githubusercontent.com/code-kasha/sk8r/main/assets/brand/logo.png" width="420">
  </picture>
</p>

# sk8r

[![CI](https://github.com/code-kasha/sk8r/actions/workflows/ci.yml/badge.svg)](https://github.com/code-kasha/sk8r/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/code-kasha/sk8r/blob/main/LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)

<!-- 2.0 notice (Akash, logs 510 and 520): remove when 2.0 is released -->
> **sk8r 2.0 is on its way.** It will be sk8r's stable release. Before it lands, the repository's layout and the
> docs are being reorganised, so some pages are moving; old links keep working until 2.0, and 2.0 comes with an
> upgrade guide. Thanks for bearing with it, it won't be long. Feedback and issues are welcome:
> [see what's open](https://github.com/code-kasha/sk8r/issues).
<!-- end 2.0 notice -->

## Keep your momentum

**Start a new AI chat and pick up where you left off.**

<a name="start-in-three-steps"></a>

### Save your next step

Install sk8r once, then reopen your terminal and chat app. [Install uv and Git first](https://github.com/code-kasha/sk8r/blob/main/docs/start.md#install-sk8r).

```text
uv tool install sk8r
uv tool update-shell
```

1. **Preview the briefing and plan.** In your Git project folder, run `sk8r pack init --dry-run`.
2. **Approve the setup.** If the preview looks right, run `sk8r pack init` and confirm when asked. It adds the briefing, your plan and a Pulse at the top of the plan.
3. **Save a real next task.** Ask your AI to add one task you actually want to do to `TODO.md`. If sk8r created a starter task, replace it. If this repository has no commits yet, review the files and make the first commit. Then ask your AI to set the Pulse's Next to that task with `sk8r pulse next`.
4. **Check the handoff.** Run `sk8r status` and check that it names your task. Run `sk8r pack` to refresh the briefing, then open a new chat in the same folder and ask **“What’s next?”**

### Run this app

In your app’s Git folder, run `sk8r run --dry-run` to preview setup and launch checks. If the plan looks right, run `sk8r run` and confirm. You can also ask your AI to follow `sk8r guide` and show you the plan first. [Set up a code project](https://github.com/code-kasha/sk8r/blob/main/docs/run.md)

### How sk8r works

When a chat gets long or its history is compacted, ask your AI to update the project briefing and plan.
Open a fresh chat in the same folder and ask "What's next?" sk8r keeps the plan and next step in files you
can use tomorrow, hand to a teammate, or give to another model.

sk8r is a free command-line tool for programmers who work with AI. It runs on your own computer.
Pronounced *skat-r*. Made for [T3 Code](https://github.com/pingdotgg/t3code).
Works with Claude Code and Codex. Website: [akashdamle.in/sk8r](https://akashdamle.in/sk8r).

**How a project moves with sk8r**

| Step | Who | What happens | Where it's kept |
|---|---|---|---|
| Plan | You and your main AI | Write the task and what "done" means | `TODO.md` |
| Build | The same AI, or another one | Reads the brief (`sk8r brief`), builds, tests | Its own branch |
| Small jobs | Optional: an AI on your computer | Does a job from a short task card; sk8r checks its files | A task card |
| Review | Your lead AI, then you | Checks the work (`sk8r step check`); you accept it | `log.md` |
| Next day | You and your AI | The chat reads the saved plan and finds the next task. | All of the above |

*One example: sk8r itself is built with Claude leading, GPT models building and a local model trying small jobs. Yours can look completely different.*

**"My agent already resumes sessions."** A fresh chat can read the briefing and plan from the project folder, even after the old session is gone. The same files work across tools, models and providers.

**Avoid compaction.** As a chat fills up, AI tools can summarize older messages to make room. Details can drop out without
you seeing what was lost, and research shows models can use information less reliably in very long inputs. Ask your AI to
update the plan and briefing while you still have room, check both, then open a new chat in the same folder and ask
"What's next?"

The early chat length warning works with Claude Code in T3 Code. Codex sends the warning, but T3 Code
0.1.14 does not display it yet. [Set up the warning](https://github.com/code-kasha/sk8r/blob/main/docs/briefing.md#chat-length-warning).

### sk8r 1.6.0: your project has a Pulse.

**Fresh chat? Switched models? No sweat. With sk8r, every beat stays in sync.**

Your beat lives right alongside your work, so your tools naturally follow its lead.

The Pulse sits near the top of your plan. It shows what's in progress, what comes next,
and which one-off jobs are still open. `sk8r pack init` sets it up by default.

**You read the Pulse. Your agent keeps the pace.**
Your agent updates it with `sk8r pulse`. You don't edit it by hand.

**Keep the beat. Don't let your project flatline.** [Set up and use the Pulse](https://github.com/code-kasha/sk8r/blob/main/docs/pulse.md).

### What sk8r adds to `AGENTS.md` and `TODO.md`

- `sk8r guard` stops AI writes that the agreement you approved doesn't allow, in Claude Code and Codex.
  [What it can and can't stop](https://github.com/code-kasha/sk8r/blob/main/docs/guard.md#what-it-can-and-cant-stop).
- `sk8r pulse` shows what's in progress and what comes next; your agent updates it with `pulse next`, `add` and `done`.

- `sk8r pack` refreshes the briefing's generated status block from the plan, keeping your notes.
- `sk8r status` shows progress, next tasks and warnings in the terminal.
- `sk8r brief` prints a handoff with the task, file rules and checks.
- `sk8r step check` flags new files outside the allowed paths, changes to records and missing commit credit.
- For a local model, [`sk8r check`](https://github.com/code-kasha/sk8r/blob/main/docs/checks.md) runs the file checks written into its task.
- [`sk8r ask`](https://github.com/code-kasha/sk8r/blob/main/docs/questions.md) saves a local model's question for you or the lead to answer.
- [`sk8r finish`](https://github.com/code-kasha/sk8r/blob/main/docs/finish.md) runs the task checks and saves the local model's result for review.

`sk8r pack init` keeps your existing `TODO.md` and adds or updates a marked block in `AGENTS.md`, keeping your own instructions.
If your task list is somewhere other than `TODO.md`, `plan/` or `docs/`, point to it with `--plan`.

At wrap-up, you or your AI still record what changed, what you decided and what comes next.

Using sk8r at work or for a client? [Check the team's rules and keep setup local until they agree.](https://github.com/code-kasha/sk8r/blob/main/docs/work-repos.md)

## Built with sk8r

sk8r is built with sk8r: six AI models, one month, over 80 recorded handoffs.
Those handoffs were recorded in the private working history. The public repository is a cleaned copy with its own history.

Claude Opus leads: it plans each step, assigns it, reviews the work and merges it. GPT models build the steps they are
given, with their tests, and the strongest one takes the hardest steps and the demanding reviews. Other models give
second opinions, and a local model tries small jobs. Every handoff is a short message on record, so any chat can see
who did what and what comes next. A person approves every step.

**Keep your team current.** When a newer model arrives, tell your lead AI, for example: "A newer GPT is out; use it
for new work instead of the old one." The lead updates the team list, keeps the old model on record as a former
teammate and refreshes the team agreement; you review the change. New work goes to the new model, sk8r flags anything
still assigned to the old one, and past work still shows who did it. sk8r's own team has moved on this way several times.

That is how sk8r is meant to be used: your AIs make the edits, and you review them. If something isn't right, say what
you'd like changed and let them fix it. Editing sk8r's files by hand works too, but it is easier to get wrong.

## See it work: an everyday example

We show it with a trip because anyone can follow one; a code project keeps the same files. You are planning a trip.
Yesterday you told a chat about your budget and your bookings. Today you open a new one:

| Without sk8r | With sk8r |
|---|---|
| **You:** What's next for my trip? | **You:** What's next? |
| **Chat:** I can't tell what's next for your trip yet. ... I also found no saved notes about the trip. | **Chat:** The next step is ... the Sintra day for Monday 12 April 2027. ... Flights (310) and the guesthouse (340) are paid, leaving 550 for everything else. |
| You explain everything again. | You go on planning. |

The trip is made up. The answers are real and shortened, both from new chats with Claude Haiku 5.5, a small model. We tried it
three times each way, with the same result. With sk8r, the chat knew the trip because the facts are in the folder. The
[whole trip, from the budget to the report](https://github.com/code-kasha/sk8r/blob/main/docs/general-projects.md#a-full-example-a-trip),
shows the files.

Want to see the difference yourself? [Try sk8r on a birthday plan](https://github.com/code-kasha/sk8r/blob/main/docs/first-try.md):
ask the same question in a new chat before and after setup.

sk8r also works for birthdays, job searches and other everyday projects. [Everyday project guide](https://github.com/code-kasha/sk8r/blob/main/docs/general-projects.md)

<a name="where-it-works"></a>

## Where sk8r runs today

| | Status |
|---|---|
| T3 Code, Claude Code, Codex | ✅ Tested daily |
| Windows | ✅ Used daily |
| Linux | ✅ Used under WSL. Automated tests run on every release. |
| Gemini CLI, Cursor, Copilot, Kiro and other file-editing AIs | 🟡 Should work, not yet tested. Tell us how it goes |
| macOS | 🟡 Automated tests only. [Tried it on a Mac?](https://github.com/code-kasha/sk8r/issues/1) |
| AIs that can't read or write your files | ❌ Not supported |

**Help wanted:** if you use sk8r with a tool or system marked 🟡, [open a platform report](https://github.com/code-kasha/sk8r/issues/new?template=platform_report.yml) with what worked and what didn't. Each report moves it toward ✅ and shapes where sk8r goes next.

## Wrap up a chat

Before you open a fresh chat, ask your AI to save what happened.

> Wrap up: update the briefing and plan with what we did and decided. Update the log if we have one. Then run
> `sk8r pack` and commit.

Never used a terminal, or stuck somewhere? [Start here](https://github.com/code-kasha/sk8r/blob/main/docs/start.md)
explains every step.

This guide covers sk8r 1.7.0, a beta release. You can find sk8r on [PyPI](https://pypi.org/project/sk8r/).

## What you get

| File in your folder | What it does |
|---|---|
| **The briefing** (`docs/context-pack.md`) | Tells the next chat what the project is, where things stand and what comes next |
| **The plan** (`TODO.md`, optionally with more files) | Tasks that are ticked off as you go, with the Pulse at the top |
| **The log** (`log.md`, for projects that aren't code) | What was done and decided, with dates |
| **The instructions** (`AGENTS.md`) | Make every chat read those first and keep them current |

## What you can do with it

| | |
|---|---|
| **Get software running** | One plan and one yes: sk8r finds out how the project starts, installs what it needs, adds run buttons to T3 Code and checks that the app answers. [How it works](#software-that-should-run) |
| **Change the model at any time** | Claude today, GPT tomorrow, a local model for small things: they all read the same files. You choose one **master** that looks after the plan. [Several models on one project](https://github.com/code-kasha/sk8r/blob/main/docs/agents.md) |
| **Back up files that live elsewhere** | A manuscript in Documents, or an app's settings folder. sk8r copies them, checks every file, and can go back to an earlier state. [Folders and checkpoints](https://github.com/code-kasha/sk8r/blob/main/docs/general-projects.md#the-rule-back-up-first) |
| **Share a list without private details** | Your account name, computer name and home folder are replaced, and likely passwords are refused. [Share a list](https://github.com/code-kasha/sk8r/blob/main/docs/general-projects.md#share-a-list) |

### Software that should run

Downloading a project is easy. Getting it to *run* is the hard part: which version of Python, which tool
installs the rest, which settings are missing, and did it really start? Your chat shows you one plan:

```text
Chat:  1. Write sk8r.toml (preset django, python=uv inferred from uv.lock)
       2. Write 3 run buttons into T3 Code (backup first)
       3. Setup: uv sync
       4. Add app settings for dev to .env: SECRET_KEY, DEBUG (names only)
       5. Start check: wait for http://127.0.0.1:8000/admin/login/, then stop
       Approve?
You:   approve it
Chat:  configured ✓  dependencies installed ✓  dry-run verified ✓  launched ✓ (HTTP 200)
```

This is shortened from a real run on a Django project. It took about 11 seconds from the yes to the app's answer, with the
dependencies already there. The [results](https://github.com/code-kasha/sk8r/blob/main/results/README.md) include it and
the runs that went less well.

Presets cover Django, Next.js, Vite with Django or FastAPI, Django with Expo, simple Python servers and PowerShell apps
([all presets](https://github.com/code-kasha/sk8r/blob/main/docs/presets.md)). You can describe others yourself.
See [Set up a code project](https://github.com/code-kasha/sk8r/blob/main/docs/run.md) for the plan, the T3 Code buttons and what to do if setup stops.
Without a chat, use `sk8r run --dry-run` to see the plan and `sk8r run` to carry it out.

## Is it safe?

- **You see the plan first.** Setups, installations and restores wait for your yes.
- **It can be taken back, within limits.** `sk8r undo` reverses recorded setup changes. It leaves files you’ve edited and user-level installs, such as PowerShell modules, in place.
- **Your notes stay in your folder.** sk8r has no account, no server and no AI model of its own. It sends nothing anywhere. The
  tools that it starts for you, such as uv, do go online to install things.
- **Your chat's AI does see the files it reads.** So keep passwords and account numbers out of your notes.
- **Passwords in `.env` files are never shown or copied,** and sk8r never stops a program that it didn't start.
- **A project's commands run only after you approved them** on your computer. If they change, you are asked again.

**What it doesn't do:** sk8r doesn't make a model smarter, and it doesn't check whether an answer is right. It also doesn't
record your chats. What nobody writes down, the next chat doesn't know. That is why you end with "Wrap up".

## Documentation

- [Ask your AI whether sk8r fits your work](https://github.com/code-kasha/sk8r/blob/main/docs/start.md#is-sk8r-for-me)
- [Start here](https://github.com/code-kasha/sk8r/blob/main/docs/start.md): install, first project, daily habits, problems
- [All guides](https://github.com/code-kasha/sk8r/blob/main/docs/README.md), sorted by what you want to do, with
  [every command](https://github.com/code-kasha/sk8r/blob/main/docs/README.md#all-commands) in one line each
- [Word list](https://github.com/code-kasha/sk8r/blob/main/docs/words.md) for terms like commit, pack and master
- [Changelog](https://github.com/code-kasha/sk8r/blob/main/CHANGELOG.md)

## Planned

None of this is available yet, and it may change.

- **A shared workspace** for several projects, computers and people
- **After 2.0, backup and move:** take a project to another computer, with its history and unfinished work
- **After 2.0, Word and Excel export,** tools for checking web apps, and more presets

## Contributing

Tell us about a project you run with sk8r, or add a
[preset](https://github.com/code-kasha/sk8r/blob/main/docs/contributing-presets.md) for software you use. It is a small
data file with a test. [CONTRIBUTING.md](https://github.com/code-kasha/sk8r/blob/main/CONTRIBUTING.md) explains how.

## Support

Donations help pay for the AI subscriptions used to build sk8r. You can give through
[GitHub Sponsors](https://github.com/sponsors/code-kasha), or by UPI from India on
[akashdamle.in/support](https://akashdamle.in/support). Donations are voluntary and come with no perks. Thank you.

## License

[MIT](https://github.com/code-kasha/sk8r/blob/main/LICENSE) © 2026 Akash Damle
