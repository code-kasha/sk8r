# Start here

This page takes you from installation to a first project in about ten minutes.

Want to see what changes first? Try [the birthday example](first-try.md). You'll ask the same question in a new chat
before and after setup.

- [What you need](#what-you-need)
- [Install sk8r](#install-sk8r)
- [Set up your first project](#set-up-your-first-project)
- [What is in the folder now](#what-is-in-the-folder-now)
- [Four habits that make it work](#four-habits-that-make-it-work)
- [Changing to another chat or model](#changing-to-another-chat-or-model)
- [If something doesn't work](#if-something-doesnt-work)
- [Update or remove sk8r](#update-or-remove-sk8r)
- [Word list](words.md)

## What you need

- **An AI chat that can work in a folder on your computer.** It must be able to read and change files and run
  commands there, as chats in [T3 Code](https://github.com/pingdotgg/t3code), Claude Code and Codex can. A chat on a
  website usually can't.
- **Two free programs,** which you install once: uv, which installs sk8r, and Git, which keeps the history of your
  project files. Your AI can run the Git commands for you.
- **Windows or Linux.** macOS testing is limited to GitHub Actions. sk8r has yet to be tested on a real Mac.
  See [where sk8r works](../README.md#where-it-works).

## Install sk8r

1. **Install uv and Git.** Follow their own pages: [uv](https://docs.astral.sh/uv/getting-started/installation/) and
   [Git](https://git-scm.com/downloads). Then open a new terminal window. On Windows, that is the app called
   Terminal or PowerShell.
2. **Install sk8r.** Type these lines one after the other:

   ```text
   uv tool install sk8r
   uv tool update-shell
   ```

   The second line makes sure that your computer finds sk8r afterwards.
3. **Close and reopen** the terminal and your chat app. Then check:

   ```text
   sk8r --version
   ```

   If you see a version number, it works. An interactive terminal also shows the sk8r mark.
   The banner says “Built and tested on Windows. Not tested on Linux, macOS or other terminals.”
   Scripts and chats see the version line by itself.

You can also ask a chat that is allowed to run commands to do these steps for you.

## Set up your first project

For a work or client repo, check the team's rules first. See [Using sk8r in work and client repos](work-repos.md).

Is your project **software that should run**, such as a website? Then go to [Code projects](#code-projects) below.
For anything else:

1. **Make a folder** for the project, such as `lisbon-trip`. [Open it as a project in your chat app](#open-the-project-in-a-chat).
2. **Start a chat there** and ask: "Can you run `sk8r --version`?" If it can't find sk8r, close and reopen the chat app and ask again.
3. **Send this message:**

   > Set this folder up with sk8r. It is not a code project. Run `git init` first if needed, then follow
   > the instructions for an everyday project in `sk8r guide`. Show me what will be created and wait for my OK. After that, ask me what the project
   > is about, fill in the briefing and the plan, and commit. Then run
   > `sk8r pack` and commit again.

4. **Answer its questions.** It asks which model is the **master**, the one that looks after the plan. If you use one chat, say
   "only this one". If you use several models, say which one should look after the plan, and name the others.
5. **Say yes** when you have seen the list of files. If the folder is new to Git, `git init` prepares a hidden folder for
   the history of your notes before the preview. sk8r starts writing your project files after your yes.
6. **Tell the chat about the project.** It uses your answers to fill in the briefing and plan. It saves the first version in Git,
   then refreshes the briefing with `sk8r pack` and saves that update. If Git needs an author name and email, set them
   in the project folder before making the first commit. Replace the example name and email with yours.

   ```text
   git config user.name "Your Name"
   git config user.email "you@example.com"
   ```

   These settings apply to this repository.

### Open the project in a chat

In T3 Code, choose **Add Project**, then **Local folder**, and open the folder you made. Choose **New thread** and
pick that project if T3 Code asks. Check that the project name at the top is the one you want.
See [starting a thread in T3 Code](https://github.com/pingdotgg/t3code/blob/main/docs/user/thread-sidebar.md#start-a-thread).

In another chat app, look for the button to open a project folder. For a chat you run in a terminal, start it inside
the folder.

### Code projects

sk8r can also find out how the software is started, install what it needs, add run buttons to T3 Code and check
that the app really answers. Open the project's folder, start a chat and send:

> Set this project up with sk8r; follow `sk8r guide`.

You get one numbered plan and say yes once. [Set up a code project](run.md) explains each step.

## What is in the folder now

| File | What it is for | Do you need to open it? |
|---|---|---|
| `docs/context-pack.md` | **The briefing:** what the project is, where things stand, what comes next | Now and then, to see whether it is right |
| `TODO.md` | **The plan:** tasks that are ticked off | When you like |
| `log.md` | **The log:** what was done and decided, with dates | When you want to look something up |
| `AGENTS.md` | Tells every chat to read the files above first | No |
| `CLAUDE.md` | Sends Claude to `AGENTS.md`, because Claude Code looks for this name | No |
| `sk8r.toml` | sk8r's settings, such as the master model | Rarely |

A code project gets the settings file first. The briefing and the plan come when you want them: ask the chat for `sk8r pack init`.
It has no `log.md`, because Git already keeps the history of the code.

These are ordinary text files. Tell your AI what to change and review its edits. You can also open them in any
editor, and the files stay yours if you stop using sk8r.

## Four habits that make it work

1. **Start a new chat with "What's next?"** It reads the files and tells you.
2. **Say when something is decided.** "We take the guesthouse, because it is closer to the station. Log it." Then
   no later chat starts that discussion again.
3. **Add what you don't want to forget.** "Add this to the plan: ask about the airport bus."
4. **End with "Wrap up".** This is the most important one:

   > Wrap up: write what we did and decided into this project's briefing, plan and log. Then run `sk8r pack` and commit.

   For code projects, ask for a commit of the work. If you added a briefing and plan with `sk8r pack init`, ask the chat
   to update those files and run `sk8r pack` before it commits. Use the log part of the message when your project has a log.

   sk8r doesn't record your chats. What isn't written down, the next chat doesn't know.

You can look at the progress yourself at any time, without a chat. Open a terminal in the folder and type
`sk8r status`.

## Changing to another chat or model

Start a new chat whenever the old one gets long or slow, or starts to repeat itself. Wrap up first, then open
a new chat **in the same folder** and ask "What's next?".

The new chat can use another model, also one from another company. Use a cheaper one for small things
and a stronger one for hard ones. They all read the same files.

When several models work on one project regularly, see [Several AI models on one project](agents.md).
If you run a model on your own computer, give it a small task with [checks](checks.md) for the files it should produce.
It can [ask for a missing fact](questions.md) or [report a finished result](finish.md). The master uses the saved question
or result to decide what to do next.

## If something doesn't work

| What you see | What to do |
|---|---|
| `sk8r` is not found | Run `uv tool update-shell`. Then close and reopen the terminal and the chat app |
| `uv` is not found | Close and reopen the terminal after installing uv |
| `not inside a Git repository` | Ask the chat to run `git init` in the folder, or type it yourself |
| The new chat knows nothing about the project | Check that it was started in the right folder. Then say: "Read `AGENTS.md` and the files it names. What's next?" |
| The briefing is still empty | Ask the chat to fill in the briefing and plan, make the first commit if needed, then [wrap up](#four-habits-that-make-it-work) |
| `no commits yet` | Review and commit the generated files. Then run `sk8r pack` to refresh the briefing |
| You don't know what is wrong | Type `sk8r doctor` in the folder. It changes nothing, and says what is missing and how to fix it |

## Update or remove sk8r

- **Update:** `uv tool upgrade sk8r`
- **Take the setup out of a project:** `sk8r undo --dry-run` shows what would be removed, and `sk8r undo` does it after
  your yes. Files that were changed since then are left alone.
- **Remove sk8r from the computer:** `uv tool uninstall sk8r`. Your projects and notes stay as they are.

## Where to go next

- [Everyday projects](general-projects.md): a whole trip from the budget to the report, more ideas, and backups of
  files that live outside the folder
- [Set up a code project](run.md)
- [Word list](words.md)
- [All guides](README.md)
