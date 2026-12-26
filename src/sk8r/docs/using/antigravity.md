# Set up sk8r for Antigravity

Use the `antigravity` extension to add three things to a project: a check before Antigravity edits a file or runs a delete/move command, a notice if a command changes the project's rule files, and a session-start summary.

> **What the guard does:** It checks file edits before they happen. It stops the usual commands that would delete or move your project or its Git history. If another command changes your project's rules, your AI is told to let you know.
>
> **What stays your responsibility:** The guard can be bypassed. A script or an unusual command can still change or delete your files, and the guard may not notice. Watch what your AI runs, and keep a backup outside the project. It's a helmet, not a wall.

Run these commands from the project directory with an installed sk8r build that includes the
`antigravity` extension. The `sk8r-antigravity-hook` executable must be on Antigravity’s hook `PATH`, installed outside the project.

## Preview and install

```sh
sk8r --ext antigravity setup plan --mode project --json
```

Review the full plan, including any changes to existing plugin files. The extension manages
`.agents/plugins/sk8r/plugin.json`, `.agents/plugins/sk8r/hooks.json`, and
`.agents/plugins/sk8r/skills/sk8r/SKILL.md`. Project setup can also create or update sk8r’s
project files. Plugin installation requires project mode. Local setup skips the plugin files.
Run setup again after updating sk8r to refresh an older plugin install.
Copy the `plan_digest` from the preview and use it in place of `PLAN_DIGEST`.

```sh
sk8r --ext antigravity setup apply --mode project --yes --expect-digest PLAN_DIGEST
```

Have the project owner commit a valid `sk8r.toml` policy and agreement file, usually
`AGENTS.md`. If setup changed the policy, review and commit those changes before running Doctor.

```sh
sk8r --ext antigravity doctor
sk8r --ext antigravity ext run antigravity-info
```

Doctor compares the installed files with the versions shipped in your sk8r build (reporting an untouched earlier plugin as from an older version), runs
`sk8r-antigravity-hook --check`, and checks the committed policy and agreement. Confirm that Antigravity has loaded the plugin and can
run its hook in the client’s environment before relying on it.

**sk8r can only say no when Antigravity can hear it.** If the hook can't start, takes too long, or crashes, Antigravity lets file edits and delete or move commands through without a check.
Run Doctor after every change to your setup.

## What to expect in a session

For covered file-edit tools, the hook denies writes when it cannot determine a single safe target or the client
omits the model identity. It also denies writes to the installed plugin directory and to the guard files
of Claude Code, Codex and OpenCode, and checks
named models against the project’s active teammates. A file inside a nested sk8r project follows that project's agreement, and files with hard links
can't be edited. When the client explicitly reports
`auto`, a write that passes the path and policy checks still needs approval.

Before Antigravity runs `run_command`, the hook checks the command targets (using PowerShell rules on Windows and Bash rules on Linux/macOS, and honoring `Cwd` when given) and stops commands that would delete or move the project folder, its Git history, the home folder, `sk8r.toml`, the agreement file, any tool's guard files, or another sk8r project. It also stops `git rm` (including `--cached`), `git mv`, and `git worktree remove` when they target those protected files or projects, and checks the commands inside `git submodule foreach` and `git rebase -x` / `--exec`. When the working folder or target isn't clear, the hook says no rather than guessing.

After a turn (`PostInvocation`), sk8r checks whether `sk8r.toml`, the agreement file, or any tool's guard files changed, appeared, or disappeared. If so, it injects a short system message telling Antigravity to let you know without replacing any command output. At session start, the plugin surfaces the project’s Pulse, open handoff count, and any uncommitted rule drift.
Use the [handoff guide](handoff.md) to read the next steps and references for a specific handoff.

## Choices and boundaries

- **Git commands (sk8r's choice):** sk8r stops `git rm` (including `--cached`), `git mv`, and `git worktree remove` when they hit protected files, guard files, the project, its Git history, or another sk8r project, and checks commands inside `git submodule foreach` and `git rebase -x` / `--exec`. By choice, sk8r leaves `git reset --hard`, `git clean`, `git checkout -- .`, `git restore`, `git switch -f`, `git stash drop`, `git branch -D`, and `git push --force` to you: sk8r protects the rules and the project, while unsaved work and branch history are yours to manage.
- **Saved Git settings and nicknames (sk8r's choice):** sk8r reads the command, not your saved Git settings. If you've pointed Git at another folder, sk8r doesn't know. sk8r doesn't look up nicknames (aliases) in Git or `gh` either. If you saved one that deletes things, you decided what it does. What the command itself shows is checked: `git rm`, `git mv` and the other checked Git commands are stopped when Git settings in the same command could move the target folder, and so is saving a nickname with a delete or move command in it, with `git config alias.<name>` or `gh alias`.
- **Scripts and unusual commands (sk8r's choice):** sk8r reads commands statically and does not inspect scripts, interpreter calls that delete files directly (such as Python's `shutil.rmtree`), unusual tools (such as `robocopy /MIR`, `rsync --delete`, or `[IO.File]::Delete(...)`), or MCP tools.
- **Files outside sk8r projects (sk8r's choice + Antigravity's permissions):** A file in another sk8r project follows that project's agreement. Files outside every sk8r project are left to Antigravity's own permissions. By default it asks you first, but the Auto and Turbo presets ask less.
- **Hook launch failures, trust, and per-command cost (Antigravity's behavior):** **If the hook can't start, takes too long, or crashes, Antigravity lets file edits and delete or move commands through.** sk8r cannot make Antigravity fail closed when the hook binary is missing. Antigravity runs `PreToolUse` on every `run_command` and `PostInvocation` once per turn (it has no command-argument filter), adding roughly a third of a second per hook call on Windows. Antigravity's own settings can switch the plugin off, and Antigravity can hold back project hooks until you trust the folder; Doctor can't see either.

## Remove it

Delete `.agents/plugins/sk8r/`.

See the [Antigravity truck reference](../code/trucks/antigravity.md) for hook coverage and implementation details.
