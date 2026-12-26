# Set up sk8r for OpenCode

The `opencode` extension connects OpenCode v2 to sk8r: it checks file edits and delete/move shell commands before they happen, watches for commands that change the project's rule files, and adds a short read-only summary of the project's Pulse and open handoffs at session start and after compaction.

> **What the guard does:** It checks file edits before they happen. It stops the usual commands that would delete or move your project or its Git history. If another command changes your project's rules, your AI is told to let you know.
>
> **What stays your responsibility:** The guard can be bypassed. A script or an unusual command can still change or delete your files, and the guard may not notice. Watch what your AI runs, and keep a backup outside the project. It's a helmet, not a wall.

You need OpenCode v2 (verified on `v2.6.7`) and an installed sk8r build that includes the `opencode` extension. `sk8r-opencode-hook` must be on the `PATH` of the shell or app that starts OpenCode.

The project owner must also prepare and commit an [agreement](setup.md#check-the-project-agreement): `[agents]` and `[teammates]` in `sk8r.toml`, plus the agreement file. Under `[teammates]`, list the active OpenCode model as `provider/model` (for example `opencode/deepseek-v4.1-flash-free`) or by its bare model ID. With `provider/model`, only that provider is accepted. If the model's own name contains a slash, write all of it, provider first.

## Preview and install

Run these from the repository root:

```sh
sk8r --ext opencode setup plan --mode project --json
```

Review the plan. Setup writes `.opencode/plugins/sk8r.js` and `.opencode/skills/sk8r/SKILL.md`. It never modifies `opencode.json` or `opencode.jsonc`, so your existing OpenCode settings stay untouched. Run setup again after updating sk8r to refresh an older plugin install (Doctor reports untouched earlier versions as from an older version). Copy the `plan_digest` from the preview and use it in place of `PLAN_DIGEST`:

```sh
sk8r --ext opencode setup apply --mode project --yes --expect-digest PLAN_DIGEST
```

Commit the result, including any change to `sk8r.toml`. Then verify it:

```sh
sk8r --ext opencode doctor
sk8r-opencode-hook --check
```

**Everyone who uses OpenCode in this repository now needs `sk8r-opencode-hook` on `PATH`, installed outside the project.** If the hook cannot run, the plugin blocks file edits and checked delete/move commands.

Local setup (`--mode local`) writes no OpenCode project files.

## What to expect in a session

- **Session start and compaction:** The plugin adds a short reference note with the current Pulse, open handoff count, and any uncommitted rule drift. Run `sk8r handoff list` and `sk8r handoff read <id>` for full details.
- **File edits:** Before OpenCode runs `write`, `edit`, `patch`, `apply_patch`, or `multiedit`, the plugin checks that:
  - the active model matches an active teammate in the committed `sk8r.toml`, by its `model` or its short name
  - the target is not `sk8r.toml`, the agreement file, a `never_create` match, or a hard-linked / non-regular file
  - the target is not under `.opencode/plugin/`, `.opencode/plugins/`, `.opencode/skills/sk8r/`, or any `opencode.json` / `opencode.jsonc` file at any depth
  - the target is not a guard file of Claude Code, Codex or Antigravity
- **Shell commands:** Before OpenCode starts a shell command (`shell.create.before`), the plugin checks a fast JavaScript filter so clearly harmless commands skip starting Python altogether. Any command that could delete or move files, runs `git rm`, `git mv`, `git worktree remove`, `git submodule foreach`, `git rebase -x`/`--exec`, `gh alias`, or `rg --pre`, uses shell syntax, contains non-ASCII characters, or is long is sent to `sk8r-opencode-hook` with the exact shell (PowerShell, Bash, or `cmd`) and working folder OpenCode reports. Commands targeting the project folder, its Git history, the home folder, `sk8r.toml`, the agreement, any tool's guard files, or another sk8r project are stopped. If `sk8r-opencode-hook` cannot run for a checked command, the plugin blocks it.
- **Rule-change notices:** After a `shell` tool call finishes (`tool.execute.after`), sk8r checks `sk8r.toml`, the agreement, and all guard files in the background without altering the command's result, and adds a note on the next session turn if anything changed.
- When an edit or command passes, OpenCode's own permission prompts still apply.

## Choices and boundaries

- **Git commands (sk8r's choice):** sk8r stops `git rm` (including `--cached`), `git mv`, and `git worktree remove` when they hit protected files, guard files, the project, its Git history, or another sk8r project, and checks commands inside `git submodule foreach` and `git rebase -x` / `--exec`. By choice, sk8r leaves `git reset --hard`, `git clean`, `git checkout -- .`, `git restore`, `git switch -f`, `git stash drop`, `git branch -D`, and `git push --force` to you: sk8r protects the rules and the project, while unsaved work and branch history are yours to manage.
- **Saved Git settings and nicknames (sk8r's choice):** sk8r reads the command, not your saved Git settings. If you've pointed Git at another folder, sk8r doesn't know. sk8r doesn't look up nicknames (aliases) in Git or `gh` either. If you saved one that deletes things, you decided what it does. What the command itself shows is checked: `git rm`, `git mv` and the other checked Git commands are stopped when Git settings in the same command could move the target folder, and so is saving a nickname with a delete or move command in it, with `git config alias.<name>` or `gh alias`.
- **Scripts and unusual commands (sk8r's choice):** sk8r reads commands statically and does not inspect scripts, interpreter calls that delete files directly (such as Python's `shutil.rmtree`), unusual tools (such as `robocopy /MIR`, `rsync --delete`, or `[IO.File]::Delete(...)`), MCP tools outside the `edit` permission umbrella, or direct non-edit writers (`generate_image`, `generate_video`, or `Bun.write` under `full_codemode`).
- **OpenCode v2 only (sk8r's choice):** OpenCode v1 is not supported; OpenCode v2's default `{ id, setup }` plugin loader is required.
- **Files outside sk8r projects (sk8r's choice + OpenCode's default):** A file in another sk8r project follows that project's agreement. Files outside every sk8r project are left to OpenCode, and **by default OpenCode edits them without asking**. To be asked, add this rule to `permissions` in your `opencode.json`: `{ "action": "external_directory", "resource": "*", "effect": "ask" }`. [OpenCode permissions](https://opencode.ai/docs/permissions)
- **Custom shell tools and global config (OpenCode's behavior):** When OpenCode provides the `shell.create.before` hook (as in OpenCode v2.6.7), the plugin relies on that hook instead of checking custom shell-permission tools separately (a custom tool that runs through OpenCode's shell is still checked; one that spawns a process directly is not). Global OpenCode settings and plugins under `~/.config/opencode/` are outside the repository guard.
- **Ambiguous Windows paths (sk8r's choice):** On native Windows, POSIX-style `/c/...` or `/mnt/c/...` paths are rejected conservatively.

## Remove it

Delete `.opencode/plugins/sk8r.js` and `.opencode/skills/sk8r/`.

See the [OpenCode truck reference](../code/trucks/opencode.md) for the design decisions.
