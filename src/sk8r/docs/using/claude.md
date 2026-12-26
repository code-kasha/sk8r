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

## What it doesn't cover

- **Start Claude Code in the repository's root folder.** Claude Code only loads the shared project settings from the folder it starts in, so a session started in a subfolder runs without the check.
- The check starts for the usual delete and move commands, also behind `sudo`, `timeout` or `xargs` and inside loops. It also starts for `bash -c`, `eval`, `pwsh`, `cmd` and `find` with `-delete` or `-exec`. Other commands run without it, for example `git clean`, `git rm`, `robocopy /MIR`, `rsync --delete`, `[IO.File]::Delete(...)`, `ssh host "rm ..."` or `python -c "..."`.
- A script, an interpreter call that deletes files directly (such as Python's `shutil.rmtree`), a custom tool, or an MCP tool can still change or delete files without triggering the pre-command stop.
- A file in another sk8r project follows that project's agreement. Files that don't belong to a sk8r project, such as Claude's own plans and memory, aren't checked.
- Doctor reads the settings files in the project's root folder. It can't see `disableAllHooks` in your user settings, on the command line, or in the main checkout when you work in a worktree.

## Remove it

Delete the `sk8r-claude-hook` entries from `.claude/settings.json`, and delete `.claude/skills/sk8r/`.

See the [Claude Code truck reference](../code/trucks/claude.md) for the design decisions.
