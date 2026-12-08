# All commands

You rarely type these yourself. Ask your chat in plain words, and it runs them. Details are in the
[reference](reference.md), and `sk8r <command> --help` shows how each one is used.

If you're new to sk8r, [try it on a birthday plan](first-try.md) to see what a fresh chat can pick up from your files.
Look up unfamiliar words in the [word list](words.md).

**Three options to remember:** `--dry-run` shows what a command would do and changes nothing. `--json` prints the answer for
scripts and AI models. `--yes` skips the question, for a chat that already has your OK. Not every command has all three.

## Every project

| Command | What it does | Changes files? |
|---|---|---|
| `sk8r status` | Shows the progress, the next tasks and warnings | No |
| `sk8r doctor` | Says what is missing and how to fix it | No |
| `sk8r pack init` | Adds the briefing, the plan and the instructions for AI chats (`--general` for projects that aren't code) | After your yes |
| `sk8r pack` | Refreshes the progress and the task list in the briefing. The chat updates the rest | Only its own part of the briefing |
| `sk8r undo` | Takes back what sk8r changed in this project | After your yes |
| `sk8r guide` | Prints the instructions that an AI chat follows | No |
| `sk8r defaults` | Shows your own preferences for all projects (`path`: where they are; `init`, `set`, `unset`: change them) | Only your preferences |
| `sk8r hook show`, `sk8r remind claude --show-config` | Print the optional [hook and reminder](hooks.md) | No |
| `sk8r context install claude\|codex`, `sk8r context remove claude\|codex` | Add or remove a [project chat length hook](context-warning.md) with `--dry-run` and `--yes` | Yes |
| `sk8r context observed [--tool claude\|codex] [--json]` | Show aggregate automatic compactions and refresh local estimates | Private cache only |

## Folders outside the project

| Command | What it does | Changes files? |
|---|---|---|
| `sk8r checkpoint save <label>` | Copies the named folders and checks every copied file | Adds a copy, after your yes |
| `sk8r checkpoint list`, `sk8r checkpoint verify <label>` | Lists the copies, or checks one again | No |
| `sk8r checkpoint guard` | Says whether everything is backed up as it is now | No |
| `sk8r checkpoint switch <label>` | Goes back to a copy, after backing up the current state | After your yes |
| `sk8r share` | Makes a local copy of chosen files without private details | Adds a copy, after your yes |

## Code projects

| Command | What it does | Changes files? |
|---|---|---|
| `sk8r run` | Finds out what the project is, sets it up, adds buttons and checks that it starts | After your yes |
| `sk8r start <profile>` | Starts the app, with one terminal tab for each of its programs | No |
| `sk8r setup <profile>` | Installs what the project needs | After your yes |
| `sk8r verify <profile> --tab <tab>` | Starts one part, waits for an answer and stops it again | Only a log |
| `sk8r trust` | Shows the commands a project may run on this computer, and asks for your approval | Only your approvals |
| `sk8r presets list`, `show`, `detect` | Shows the kinds of software that sk8r knows, and which one fits | No |
| `sk8r init --preset <name>` | Copies a preset's profiles into `sk8r.toml` | `sk8r.toml` |
| `sk8r config check` | Looks for mistakes in `sk8r.toml` | No |
| `sk8r t3 clean` | Removes old sk8r buttons from T3 Code's settings | After your yes, with a backup |
| `sk8r shortcut <shell>` | Prints an optional `start` command for your terminal | No |

## Several AI models

| Command | What it does | Changes files? |
|---|---|---|
| `sk8r team` | Shows each model, its role and its open tasks | No |
| `sk8r team init`, `sk8r team refresh` | Adds the agreement between the models to `AGENTS.md`, or updates it | `init` after your yes, `refresh` on the records branch |
| `sk8r brief <task>` | Prints the first message for the model that gets this task | Records when a local task was given out in Git's private folder |
| `sk8r step new <branch> --from <base>` | Starts a task on its own Git branch | After your yes |
| `sk8r step check <branch> --from <base>` | Reviews what was done there | No |
| `sk8r check <task>` | Runs the [checks](checks.md) written into a local model's task | No |
| `sk8r ask <task> "<question>"` | Saves a local model's [question](questions.md) for you or the lead to answer | Adds a question file |
| `sk8r answer <number> "<answer>" --from-owner` | Saves [your answer](questions.md#who-may-answer) for the next session | Adds to the question file |
| `sk8r finish <task> "<summary>"` | Runs any task checks and [records a local model's result](finish.md) for the lead to review | Adds to the model's log |

For the order to use these commands in, see [Give a small task to a local model](agents.md#give-a-small-task-to-a-local-model).

## Files that sk8r uses

| File | Where | What it holds |
|---|---|---|
| `sk8r.toml` | The project's folder | The project's name and kind, where the plan and the briefing are, how the app starts, the models, named folders, files to share |
| `docs/context-pack.md` | The project's folder | The briefing. sk8r changes only its marked part |
| `AGENTS.md`, `CLAUDE.md` | The project's folder | Instructions for AI chats. sk8r changes only its marked parts |
| `TODO.md`, `log.md` | The project's folder | The plan and, for projects that aren't code, the log. sk8r creates them once and only reads them afterwards |
| `t3.json` | The project's folder | Shared T3 Code buttons, if you use them. Only entries that start with `sk8r-` are sk8r's |
| `defaults.toml` | `%APPDATA%\sk8r\` on Windows, `~/.config/sk8r/` elsewhere | Your preferences |
| `trust.json`, `t3-projects.json`, `t3-backups/` | Beside `defaults.toml` | Commands you approved, T3 project ids, and the newest 3 backups of T3 Code's settings |
| Undo history, setup records, logs | `.git/sk8r/` in the project | Only for this computer; never committed |

Some projects use a [worktree](words.md) with private records in a different Git folder. sk8r refuses to use its private `sk8r` folder when it or a path it needs there is a symbolic link or Windows junction.
