# Set up sk8r for Claude Code

The `claude` extension adds three things to a project: a check before Claude Code edits a file or runs a delete/move command, a background notice if a command changes the project's rule files, and a short summary of the project's Pulse and open handoffs when a session starts.

> **What the guard does:** It checks file edits before they happen. It stops the usual commands that would delete or move your project or its Git history. If another command changes your project's rules, your AI is told to let you know.
>
> **What stays your responsibility:** The guard can be bypassed. A script or an unusual command can still change or delete your files, and the guard may not notice. Watch what your AI runs, and keep a backup outside the project. It's a helmet, not a wall.

You need Claude Code 2.1.345 or later, and an installed sk8r build that includes the `claude` extension. `sk8r-claude-hook` must be on the `PATH` of the shell or app that starts Claude Code, installed outside the project.

The project owner must also prepare and commit an [agreement](setup.md#check-the-project-agreement): `[agents]` and `[teammates]` in `sk8r.toml`, plus the agreement file. Setup doesn't write these for you, and Claude can't edit files until they are committed.

## Preview and install

Run these from the project directory:

```sh
sk8r --ext claude setup plan --mode project --json
```

Review the plan. Setup adds the sk8r hooks to `.claude/settings.json` and keeps your other settings. It also writes `.claude/skills/sk8r/SKILL.md`, and it can create or update sk8r's own project files. Copy the `plan_digest` from the preview and use it in place of `PLAN_DIGEST`:

```sh
sk8r --ext claude setup apply --mode project --yes --expect-digest PLAN_DIGEST
```

Commit the result, including any change to `sk8r.toml`. Then check it:

```sh
sk8r --ext claude doctor
```

**Everyone who uses Claude Code in this repository now needs sk8r installed.** If `sk8r-claude-hook` can't run, Claude Code blocks file edits and filtered delete/move commands.

Local setup (`--mode local`) skips the Claude Code files.

## What to expect in a session

Before Claude uses `Write`, `Edit` or `NotebookEdit`, the hook checks:

- the model is an active teammate in the committed `sk8r.toml`
- the file isn't `sk8r.toml`, the agreement file, or a `never_create` match
- the file isn't a guard file: the project settings, hooks, plugins or sk8r skills of Claude Code, Codex, Antigravity or OpenCode. Changing those could switch a check off
- the file has no other names through hard links

Before Claude runs a delete or move command in Bash or PowerShell, the hook checks the command targets and stops commands that would delete or move the project folder, its Git history (including a linked worktree's shared Git folder), the home folder, the owner's rule files, any tool's guard files, or another sk8r project, also when it's deeper inside the folder. When the guard isn't sure, it says no rather than guessing:

- If a command changes folders without `&&` (for example `cd build; rm -rf *`, `cd build || exit 1; rm -rf *`, `set -e; cd build; rm -rf *`, `pushd build; ...`, or `Set-Location build; Remove-Item *`), the guard stops and asks you to chain it with `&&` (`cd build && rm -rf *`, or in PowerShell 7 `Set-Location build && Remove-Item *`) or name the folder (`rm -rf build/*` or `Remove-Item build/*`).
- If a delete or move target isn't clear — such as an unknown variable, or a piped delete (`Get-ChildItem ... | Remove-Item`, `xargs rm`) — the guard stops and asks for an explicit path.

After each Bash or PowerShell command (including failed ones), a background check compares `sk8r.toml`, the agreement file and the guard files of all tools against the last known state. If one changed, appeared or disappeared, Claude is told to let you know so you can verify the change. At session start, Claude is also told if `sk8r.toml` or the agreement still differ from the Git commit.

A denied edit or command tells Claude why, and usually what to do next. When an edit or command passes, Claude Code's normal permission prompts still apply.

To change `.claude/settings.json` yourself, edit it in your own editor.

## Choices and boundaries

Only what is special to this tool. The rest is the same in every tool: [what the guard stops, and whose choice the rest is](choices.md).

- **Command filter (Claude Code + sk8r's choice):** To avoid running Python on harmless commands, the hook starts for the usual delete and move commands (including behind `sudo`, `timeout`, `env`, `xargs`, `exec`, `ionice`, and `start`, and inside loops), for `bash`, `sh`, `dash`, `zsh`, `eval`, `trap`, `pwsh`, `powershell`, `cmd`, `find` with `-delete`, `-exec`, or `-ok`, `rg --pre`, and for `git rm`, `git mv`, `git worktree remove`, `git submodule foreach`, `git rebase -x` / `--exec`, and for saving nicknames in Git or `gh`. Other commands run without starting the hook, for example `ssh host "rm ..."` or `python -c "..."`.
- **Start Claude Code in the repository's root folder (Claude Code's behavior):** Claude Code only loads the shared project settings from the folder it starts in, so a session started in a subfolder runs without the check.
- **Settings Doctor can't see (Claude Code's behavior):** Doctor reads the settings files in the project's root folder. It can't see `disableAllHooks` in your user settings, on the command line, or in the main checkout when you work in a worktree.

## Remove it

Delete the `sk8r-claude-hook` entries from `.claude/settings.json`, and delete `.claude/skills/sk8r/`.

See the [Claude Code truck reference](../code/trucks/claude.md) for the design decisions.
