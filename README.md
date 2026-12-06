<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/code-kasha/sk8r/main/assets/brand/logo-light.png">
    <img alt="sk8r" src="https://raw.githubusercontent.com/code-kasha/sk8r/main/assets/brand/logo.png" width="420">
  </picture>
</p>

# sk8r

**Your AI chats forget. Your project shouldn't.** Every new chat starts from zero: it doesn't know what you are
working on, what you decided last week or what comes next. sk8r keeps that in a few short text files in your
project's folder. The next chat reads them and carries on, even if it is a different model.
**Keep your momentum.**

It is free, runs on your own computer, and you talk to it through the AI chat you already use. You don't need
to know how to program.

Pronounced *skat-r*. Made for [T3 Code](https://github.com/pingdotgg/t3code), and usable with other chats that
work in a folder on your computer, such as Claude Code and Codex.

[![CI](https://github.com/code-kasha/sk8r/actions/workflows/ci.yml/badge.svg)](https://github.com/code-kasha/sk8r/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/code-kasha/sk8r/blob/main/LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)

## The difference

You are planning a trip. Yesterday you told a chat about your budget and your bookings. Today you open a new one:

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

## Start in three steps

This guide covers sk8r 1.4.0, a beta release. You can find sk8r on [PyPI](https://pypi.org/project/sk8r/).

1. **Install it once.** It needs [uv](https://docs.astral.sh/uv/getting-started/installation/) and
   [Git](https://git-scm.com/downloads), which are both free:

   ```text
   uv tool install sk8r
   uv tool update-shell
   ```

   Then close and reopen your terminal and your chat app.

2. **Open your project's folder in your chat app and send one message.**

   For a trip, a job search, a book, or anything else that isn't software:

   > Set this folder up with sk8r. It is not a code project. Run `git init` first if needed, then follow the instructions for an everyday project in
   > `sk8r guide`. Show me what will be created and wait for my OK. After that, ask me what the project is about, fill
   > in the briefing and the plan, and commit. Then run `sk8r pack` and commit again.

   For software that should run:

   > Set this project up with sk8r; follow `sk8r guide`.

3. **Say yes** when you have seen the plan. Before that, the chat only prepares the folder for Git, the program that keeps
   the history of your notes.

Once the briefing and plan are in place, start a chat with **"What's next?"** and end it with:

> Wrap up: update the briefing and plan with what we did and decided. Update the log if we have one. Then run
> `sk8r pack` and commit.

A code project gets its briefing and plan from `sk8r pack init`, which the chat offers during setup.

Never used a terminal, or stuck somewhere? [Start here](https://github.com/code-kasha/sk8r/blob/main/docs/start.md)
explains every step.

## What you get

| File in your folder | What it does |
|---|---|
| **The briefing** (`docs/context-pack.md`) | Tells the next chat what the project is, where things stand and what comes next |
| **The plan** (`TODO.md`) | Tasks that are ticked off as you go |
| **The log** (`log.md`, for projects that aren't code) | What was done and decided, with dates |
| **The instructions** (`AGENTS.md`) | Make every chat read those first and keep them current |

`sk8r status` shows the progress at any time, without a chat:

```text
$ sk8r status
...
Progress: 6/11
  Phase 1: Plan and book: 4/4
  Phase 2: On the trip: 2/4
...
Next tasks:
    L14: Day 3: day trip to Sintra.
```

## What you can do with it

| | |
|---|---|
| **Keep an everyday project together** | A job search, a book, paperwork, a course, a big decision, a game setup. [Ideas and a full example](https://github.com/code-kasha/sk8r/blob/main/docs/general-projects.md) |
| **Get software running** | One plan and one yes: sk8r finds out how the project starts, installs what it needs, adds run buttons to T3 Code and checks that the app answers. [How it works](#software-that-should-run) |
| **Change the model at any time** | Claude today, GPT tomorrow, a local model for small things: they all read the same files. You choose one **master** that looks after the plan. [Several models on one project](https://github.com/code-kasha/sk8r/blob/main/docs/agents.md) |
| **Check a local model's work** | Say what the finished files should look like, such as a table's headings or the facts a summary must keep, and sk8r checks them. [Checks written into a task](https://github.com/code-kasha/sk8r/blob/main/docs/checks.md) |
| **Answer a local model's question** | When a model on your computer misses a fact, it asks and stops. Your answer is saved in the project, so the next chat carries on. [Questions and answers](https://github.com/code-kasha/sk8r/blob/main/docs/questions.md) |
| **Review a local model's result** | The model runs its checks and saves a short report. The master reads the result and decides what to accept. [When a local model is done](https://github.com/code-kasha/sk8r/blob/main/docs/finish.md) |
| **Back up files that live elsewhere** | A manuscript in Documents, or a game's saves. sk8r copies them, checks every file, and can go back to an earlier state. [Folders and checkpoints](https://github.com/code-kasha/sk8r/blob/main/docs/general-projects.md#the-rule-back-up-first) |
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

sk8r knows Django, FastAPI, Next.js, Vite and Expo projects, simple Python servers and PowerShell apps
([all presets](https://github.com/code-kasha/sk8r/blob/main/docs/presets.md)). You can describe others yourself.
See [Set up a code project](https://github.com/code-kasha/sk8r/blob/main/docs/run.md) for the plan, the T3 Code buttons and what to do if setup stops.
Without a chat, use `sk8r run --dry-run` to see the plan and `sk8r run` to carry it out.

## Is it safe?

- **You see the plan first.** Setups, installations and restores wait for your yes.
- **It can be taken back.** `sk8r undo` reverses the setup. Files that were changed since then are left alone.
- **Your notes stay in your folder.** sk8r has no account, no server and no AI model of its own. It sends nothing anywhere. The
  tools that it starts for you, such as uv, do go online to install things.
- **Your chat's AI does see the files it reads.** So keep passwords and account numbers out of your notes.
- **Passwords in `.env` files are never shown or copied,** and sk8r never stops a program that it didn't start.
- **A project's commands run only after you approved them** on your computer. If they change, you are asked again.

**What it doesn't do:** sk8r doesn't make a model smarter, and it doesn't check whether an answer is right. It also doesn't
record your chats. What nobody writes down, the next chat doesn't know. That is why you end with "Wrap up".

## Documentation

- [Start here](https://github.com/code-kasha/sk8r/blob/main/docs/start.md): install, first project, daily habits, problems
- [All guides](https://github.com/code-kasha/sk8r/blob/main/docs/README.md), sorted by what you want to do
- [All commands](https://github.com/code-kasha/sk8r/blob/main/docs/commands.md) in one line each, and the
  [reference](https://github.com/code-kasha/sk8r/blob/main/docs/reference.md) with every setting
- [Word list](https://github.com/code-kasha/sk8r/blob/main/docs/words.md) for terms like commit, pack and master
- [Changelog](https://github.com/code-kasha/sk8r/blob/main/CHANGELOG.md)

## Where it works

| Platform | Status |
|---|---|
| Windows | Tested automatically and by hand |
| Linux | Tested automatically and by hand |
| macOS | Not supported yet |

I would love to support macOS, but I have no Mac to test on yet. sk8r's automatic tests run on macOS, but I make no
promise until it has been tested on a real Mac. **Have a Mac? Please try sk8r and tell me how it went.** A
[platform report](https://github.com/code-kasha/sk8r/issues/new?template=platform_report.yml) takes a few minutes.

## Planned

None of this is available yet, and it may change.

- **A shared workspace** for several projects, computers and people
- **Backup and move:** take a project to another computer, with its history and unfinished work
- **Word and Excel export,** tools for checking web apps, and more presets

## Contributing

Tell us about a project you run with sk8r, or add a
[preset](https://github.com/code-kasha/sk8r/blob/main/docs/contributing-presets.md) for software you use. It is a small
data file with a test. [CONTRIBUTING.md](https://github.com/code-kasha/sk8r/blob/main/CONTRIBUTING.md) explains how.

## License

[MIT](https://github.com/code-kasha/sk8r/blob/main/LICENSE) © 2026 Akash Damle
