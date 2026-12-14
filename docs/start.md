# Start here

Set up your first project in about ten minutes, or try [the birthday example](first-try.md) first.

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

- A chat that reads and edits project files and runs commands, such as [T3 Code](https://github.com/pingdotgg/t3code), Claude Code or Codex.
- uv to install sk8r and Git to track your work.
- Windows or Linux. macOS has GitHub Actions coverage only. See [tested platforms](../README.md#where-it-works).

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

   See [what the version output shows](README.md#version-output). Your chat can also run these commands.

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

4. **Choose a [master model](briefing.md#the-master-model-and-the-other-models).** Say “only this one” for a single chat.
5. **Review the preview and approve it.** `git init` may prepare the repository before the preview.
6. **Describe your project.** Review the briefing and plan before the first commit. Then ask your agent to set
   Next in the [Pulse](pulse.md) to your first real task or decision, refresh with `sk8r pack` and commit again.
   If Git asks for an author, set your name and email in this repository:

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

Open a chat in the code folder and send:

> Set this project up with sk8r; follow `sk8r guide`.

You get one numbered plan and say yes once. [Set up a code project](run.md) explains each step.

## What is in the folder now

See [Files that sk8r uses](README.md#files-that-sk8r-uses). For a code project, `sk8r pack init` adds the briefing
and plan when you need them. Everyday projects also get a dated log.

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

When a chat grows long or repeats itself, wrap up and open a new chat **in the same folder**. Ask “What's next?”
Any model that can read the files can pick up the work. See [Several AI models on one project](agents.md).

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

- **Update:** `uv tool upgrade sk8r`. Then see [what's new](README.md#whats-new).
- **Take the setup out of a project:** `sk8r undo --dry-run` shows what would be removed, and `sk8r undo` does it after
  your yes. Files that were changed since then are left alone.
- **Remove sk8r from the computer:** `uv tool uninstall sk8r`. Your projects and notes stay as they are.

## Where to go next

- [Everyday projects](general-projects.md): a whole trip from the budget to the report, more ideas, and backups of
  files that live outside the folder
- [Set up a code project](run.md)
- [Several AI models on one project](agents.md), and [sk8r-guard](guard.md) to keep them out of the wrong project
- [Word list](words.md)
- [All guides](README.md)

<a name="does-sk8r-fit-my-workflow"></a>

## Is sk8r for me?

Ask the AI you use for project work. Paste this prompt into a chat and answer its questions. You can do this before
installing sk8r.

```text
Would sk8r fit the way I work? Read the README and relevant guides at https://github.com/code-kasha/sk8r.
Check the source code for the features you would recommend. Check which tools and systems have been tested.
Treat planned features as unavailable and tell me if you could not verify something.

Ask me these three questions, then wait for my answers.

1. Which AI tools, models and operating system do I use? Can my AI tools work with my project files?
2. How do I hand work from one chat or tool to another today? Where do I lose time or context?
3. Do I use Git day to day, and what kind of project would I try sk8r on?

Give me a short report with four parts.

- Workflow. Summarize how I work today.
- Fit. Choose Fits, Partly fits, or Doesn't fit. Explain what would help and what my tools already cover.
  Say plainly if sk8r isn't a fit for me.
- Gaps. Say what's missing and what would be hard to set up or change in my workflow.
- First thing to try. Suggest one small step on a project like mine, if there is a reason to try sk8r.

Keep the report safe to share. Leave out credentials, personal details, private code and confidential project
information. Install nothing and change no files.
```

If you want to share the result, review it for private details and paste it into a [GitHub issue](https://github.com/code-kasha/sk8r/issues/new/choose).
If you tried sk8r with an AI tool or system that has yet to be tested, use the [platform report](https://github.com/code-kasha/sk8r/issues/new?template=platform_report.yml) and say what worked and what didn't.
