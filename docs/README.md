# sk8r documentation

New here? Read [Start here](start.md) to set up your first project in about ten minutes.

> **sk8r 2.0 is on its way.** It will be sk8r's stable release. Before it lands, the repository's layout and the
> docs are being reorganised, so some pages are moving. Old links keep working until 2.0, and 2.0 comes with an
> upgrade guide. Thanks for bearing with it, it won't be long. Feedback and issues are welcome.
> [See what's open](https://github.com/code-kasha/sk8r/issues).

<a name="whats-new"></a>

## What's new in 1.8

**Ask "What's next?" once, for all your projects.** Run `sk8r status` in the folder above them. You see each project's next step and how much is open.

```text
What's next? 3 projects in C:\projects

recipes      2 items · Next: Add the search page
travel-blog  1 item  · Next: Choose the photos · handoff: 2 left
notes
```

- [Set it up](overview.md#set-it-up): it works without any settings if your projects have a Pulse
- [Choose what you see](overview.md#choose-what-you-see): the order, and what to leave out
- [Keep a project private](overview.md#keep-a-project-private): only its name shows, like `notes` above

It only reads. Inside a project, `sk8r status` works as before.

Earlier versions are in the [changelog](../CHANGELOG.md).

## I want to ...

### Begin

| ... | Page |
|---|---|
| ask my AI whether sk8r fits the way I work | [Is sk8r for me?](start.md#is-sk8r-for-me) |
| install sk8r and set up my first project | [Start here](start.md) |
| see what a new chat remembers with sk8r | [Your first try](first-try.md) |
| keep a side project, a job search or a learning plan together | [Everyday projects](general-projects.md) |
| use sk8r in a work or client repo | [Using sk8r in work and client repos](work-repos.md) |
| fix a problem with my first setup | [If something doesn't work](start.md#if-something-doesnt-work) |

### Pick up where I left off

| ... | Page |
|---|---|
| see what's in progress and what comes next in a fresh chat | [The Pulse](pulse.md) |
| see what's next in all my projects at once | [What's next across your projects?](overview.md) |
| hand work to a project and see how much is left | [Hand work over from a workspace](workspace-handoffs.md) |
| keep a project briefing and check what comes next | [The project briefing](briefing.md) |
| have the briefing refreshed when I commit | [Hooks and reminders](briefing.md#keep-the-briefing-current-when-you-commit) |
| get a reminder to wrap up a long chat | [Chat length warning](briefing.md#chat-length-warning) |

### Work with several AI models

| ... | Page |
|---|---|
| use several AI models on one project | [Several AI models on one project](agents.md) |
| plan, hand off and review work with an AI team | [How to run a team of AI models with sk8r](workflow.md) |
| stop an AI from changing the wrong project by accident | [sk8r-guard](guard.md) |
| spell out what a local model's finished files should look like | [Checks written into a task](checks.md) |
| save a local model's question and answer for the next chat | [When a local model has a question](questions.md) |
| review what a local model saved and see when it stopped without a result | [When a local model is done](finish.md) |

### Get software running

| ... | Page |
|---|---|
| get software running with one yes | [Set up a code project](run.md) |
| know which kinds of software sk8r recognises | [Presets](presets.md) |
| add a kind of software | [Contributing a preset](contributing-presets.md) |

### Look after files

| ... | Page |
|---|---|
| back up folders outside the project, and go back to an earlier state | [Folders and checkpoints](general-projects.md#the-rule-back-up-first) |
| share a list without private details | [Share a list](general-projects.md#share-a-list) |

## Look something up

- [All commands](#all-commands)
- [Word list](words.md): commit, pack, master and the other words you'll meet
- [Results](../results/README.md): what happened on real projects, including what went wrong
- [Changelog](../CHANGELOG.md): what changed in each version

## All commands

Ask your chat to run a command, or use `sk8r <command> --help` to see its options.

Where supported, `--dry-run` previews, `--json` returns machine-readable output and `--yes` applies an approved plan.

<a name="several-ai-models"></a>

| Command | What it does | Changes files? | Where to look |
|---|---|---|---|
| `sk8r status` | In a project: its progress, next tasks and warnings. In a workspace: what's next and tracked handoff progress | No | [Briefing](briefing.md#reference), [all your projects](overview.md) |
| `sk8r handoff track` | Save a project handoff in the workspace's tracking record | `.workspace/handoffs.toml` | [Track a handoff](workspace-handoffs.md#track-it-in-the-workspace) |
| `sk8r doctor` | Says what is missing and how to fix it | No | [Run](run.md#reference) |
| `sk8r pack init` | Sets up the briefing, plan, Pulse and instructions for AI chats (`--general` for projects that aren't code) | After your yes | [Briefing](briefing.md#reference) |
| `sk8r pack` | Refreshes the briefing's generated block and can refresh the Pulse's in-progress list | Generated blocks | [Briefing](briefing.md#reference) |
| `sk8r pulse` | Shows current work, Next and one-offs | No | [Pulse](pulse.md#reference) |
| `sk8r pulse next`, `sk8r pulse add`, `sk8r pulse done`, `sk8r pulse adopt` | Set Next, add or complete a one-off, or accept a reviewed hand edit | The Pulse in the root plan | [Pulse](pulse.md#reference) |
| `sk8r undo` | Takes back what sk8r changed in this project | After your yes | [Run](run.md#reference) |
| `sk8r guide` | Prints the instructions that an AI chat follows | No | [Run](run.md#reference) |
| `sk8r defaults` | Shows your own preferences for all projects (`path`: where they are; `init`, `set`, `unset`: change them) | Only your preferences | [Run](run.md#reference) |
| `sk8r hook show`, `sk8r remind claude --show-config` | Print the optional [hook and reminder](briefing.md#keep-the-briefing-current-when-you-commit) | No | [Briefing](briefing.md#reference) |
| `sk8r context install claude\|codex`, `sk8r context remove claude\|codex` | Add or remove the [chat length](briefing.md#chat-length-warning) and [chat-start](pulse.md#chat-start-hook) hooks with `--dry-run` and `--yes` | Yes | [Briefing](briefing.md#reference) |
| `sk8r context observed [--tool claude\|codex] [--json]` | Show aggregate automatic compactions and refresh local estimates | Private cache only | [Briefing](briefing.md#reference) |
| `sk8r checkpoint save <label>` | Copies the named folders and checks every copied file | Adds a copy, after your yes | [Everyday projects](general-projects.md#reference) |
| `sk8r checkpoint list`, `sk8r checkpoint verify <label>` | Lists the copies, or checks one again | No | [Everyday projects](general-projects.md#reference) |
| `sk8r checkpoint guard` | Says whether everything is backed up as it is now | No | [Everyday projects](general-projects.md#reference) |
| `sk8r checkpoint switch <label>` | Goes back to a copy, after backing up the current state | After your yes | [Everyday projects](general-projects.md#reference) |
| `sk8r share` | Makes a local copy of chosen files without private details | Adds a copy, after your yes | [Everyday projects](general-projects.md#reference) |
| `sk8r run` | Finds out what the project is, sets it up, adds buttons and checks that it starts | After your yes | [Run](run.md#reference) |
| `sk8r start <profile>` | Starts the app, with one terminal tab for each of its programs | No | [Run](run.md#reference) |
| `sk8r setup <profile>` | Installs what the project needs | After your yes | [Run](run.md#reference) |
| `sk8r verify <profile> --tab <tab>` | Starts one part, waits for an answer and stops it again | Only a log | [Run](run.md#reference) |
| `sk8r trust` | Shows the commands a project may run on this computer, and asks for your approval | Only your approvals | [Run](run.md#reference) |
| `sk8r presets list`, `show`, `detect` | Shows the kinds of software that sk8r knows, and which one fits | No | [Presets](presets.md) |
| `sk8r init --preset <name>` | Copies a preset's profiles into `sk8r.toml` | `sk8r.toml` | [Presets](presets.md) |
| `sk8r config check` | Looks for mistakes in `sk8r.toml` | No | [Run](run.md#reference) |
| `sk8r t3 clean` | Removes old sk8r buttons from T3 Code's settings | After your yes, with a backup | [Run](run.md#reference) |
| `sk8r shortcut <shell>` | Prints an optional `start` command for your terminal | No | [Run](run.md#reference) |
| `sk8r team` | Shows each model, its role and its open tasks | No | [Agents](agents.md#reference) |
| `sk8r team init`, `sk8r team refresh` | Adds the agreement between the models to `AGENTS.md`, or updates it | `init` after your yes, `refresh` on the records branch | [Agents](agents.md#reference) |
| `sk8r guard status` | Says whether the guard is on, and where | No | [Guard](guard.md#reference) |
| `sk8r guard install claude\|codex`, `sk8r guard uninstall claude\|codex` | Puts the guard on in that AI tool, or takes it off | That tool's user settings, after your yes | [Guard](guard.md#reference) |
| `sk8r guard restore` | Shows what changed in your team's rules, and puts an earlier version back | The rule files, after your yes | [Guard](guard.md#reference) |
| `sk8r guard allow rules`, `sk8r guard allow <folder>` | For the AI: you asked for this change in this chat | No | [Guard](guard.md#reference) |
| `sk8r brief <task>` | Prints the first message for the model that gets this task | Records when a local task was given out in Git's private folder | [Agents](agents.md#reference) |
| `sk8r step new <branch> --from <base>` | Starts a task on its own Git branch | After your yes | [Agents](agents.md#reference) |
| `sk8r step check <branch> --from <base>` | Reviews what was done there | No | [Agents](agents.md#reference) |
| `sk8r check <task>` | Runs the [checks](checks.md) written into a local model's task | No | [Checks](checks.md#reference) |
| `sk8r ask <task> "<question>"` | Saves a local model's [question](questions.md) for you or the lead to answer | Adds a question file | [Questions](questions.md#reference) |
| `sk8r answer <number> "<answer>" --from-owner` | Saves [your answer](questions.md#who-may-answer) for the next session | Adds to the question file | [Questions](questions.md#reference) |
| `sk8r finish <task> "<summary>"` | Runs any task checks and [records a local model's result](finish.md) for the lead to review | Adds to the model's log | [Finish](finish.md#reference) |

See the [local model workflow](agents.md#give-a-small-task-to-a-local-model).

### Files that sk8r uses

| File | Where | What it holds |
|---|---|---|
| `sk8r.toml` | The project's folder | The project's name and kind, where the plan and the briefing are, how the app starts, the models, named folders, files to share |
| `docs/context-pack.md` | The project's folder | The briefing. sk8r changes only its marked part |
| `AGENTS.md`, `CLAUDE.md` | The project's folder | Instructions for AI chats. sk8r changes only its marked parts |
| `TODO.md`, `log.md` | The project's folder | The plan and, for projects that aren't code, the log. sk8r sets them up and keeps the generated Pulse in the plan current when enabled |
| `t3.json` | The project's folder | Shared T3 Code buttons, if you use them. Only entries that start with `sk8r-` are sk8r's |
| `defaults.toml` | `%APPDATA%\sk8r\` on Windows, `~/.config/sk8r/` elsewhere | Your preferences |
| `trust.json`, `t3-projects.json`, `t3-backups/` | Beside `defaults.toml` | Commands you approved, T3 project ids, and the newest 3 backups of T3 Code's settings |
| Undo history, setup records, logs | `.git/sk8r/` in the project | Only for this computer; never committed |

Some projects use a [worktree](words.md) with private records in a different Git folder. sk8r refuses to use its private `sk8r` folder when it or a path it needs there is a symbolic link or Windows junction.

<a name="version-output"></a>

In a terminal, bare `sk8r` shows the mark and help; `sk8r --version` shows the mark and version.
`NO_COLOR` keeps the layout in plain text. Redirected version output contains just the version line.
The banner says “Windows: used daily. Linux: used under WSL.” and “Linux and macOS: automated tests each release.”

## Options every command takes

Use these shared options where the command's help lists them.

- `--project PATH` selects a folder in the Git repository to work on. The default is the current folder.
  For example, `sk8r status --project ./notes` reads the project in `./notes` without changing folders.
  `sk8r status` also takes the [folder above your projects](overview.md).
  `sk8r t3 clean` uses `--project ID` for a T3 project identifier.
