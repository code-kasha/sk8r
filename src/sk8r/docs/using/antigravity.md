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
If strict validation reports a missing version, preview the update and check
any local edits to `plugin.json` before applying it. If you have Antigravity's `agy` command, you can also run
`agy plugin validate .agents/plugins/sk8r --strict` from the project root after setup. The desktop app doesn't include
`agy`. Without it, skip this check: Doctor and the startup note are enough.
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

## Restart the app

An app that was open while you installed sk8r can't find `sk8r-antigravity-hook`, and then **edits go through without a check**.
A new chat doesn't change that. The app can also keep running after you close its window.

1. Save your work, then close Antigravity completely. In PowerShell: `Get-Process *antigravity* | Stop-Process -Force`.
2. Open it again from the Start menu.
3. Open the project's main folder. The app may only list folders you've opened before, so add the new one yourself.
4. Start a new conversation and ask: "What did sk8r tell you when this chat started?" The answer has to name
   `The sk8r guard ran at chat startup.`

## Find the model ID

`sk8r.toml` needs the model ID, but the app only shows a name. **The level is part of the ID,** so switching from High to
Medium is another model for the guard. Add one `[teammates.NAME]` table for each level you use.

| Name in the menu | Model ID |
| --- | --- |
| Gemini Neon High | `gemini-4-neon-high` |
| Gemini Carbon High | `gemini-4-carbon-high` |
| Gemini Hydrogen High | `gemini-4-hydrogen-high` |
| Gemini Helium High | `gemini-helium-high`, without the 4 |
| Claude Opus 5.5 High | `claude-opus-5-5-high` |

For another level, change the last word. The IDs come from `agy models` (version 1.6.7, 31 December 2026). In the app, we've only
tried the first one. If you have `agy`, run `agy models` for the current list. To check an ID, ask for one ordinary edit in a
chat that got the startup note: if it's saved, the ID is right.

## What to expect in a session

For covered file-edit tools, the hook denies writes when it cannot determine a single safe target or the client
omits the model identity. It also denies writes to the installed plugin directory and to the guard files
of Claude Code, Codex and OpenCode, and checks
named models against the project’s active teammates. A file inside a nested sk8r project follows that project's agreement, and files with hard links
can't be edited. When the client explicitly reports
`auto`, a write that passes the path and policy checks still needs approval.

Before Antigravity runs `run_command`, the hook checks the command targets (using PowerShell rules on Windows and Bash rules on Linux/macOS, and honoring `Cwd` when given) and stops commands that would delete or move the project folder, its Git history, the home folder, `sk8r.toml`, the agreement file, any tool's guard files, or another sk8r project. When the working folder or target isn't clear, the hook says no rather than guessing.

After a turn (`PostInvocation`), sk8r checks whether `sk8r.toml`, the agreement file, or any tool's guard files changed, appeared, or disappeared. If so, it injects a short system message telling Antigravity to let you know without replacing any command output. At session start, the plugin surfaces the project’s Pulse, open handoff count, and any uncommitted rule drift.
Use the [handoff guide](handoff.md) to read the next steps and references for a specific handoff.

## Choices and boundaries

Only what is special to this tool. The rest is the same in every tool: [what the guard stops, and whose choice the rest is](choices.md).

- **Files outside sk8r projects (sk8r's choice + Antigravity's permissions):** A file in another sk8r project follows that project's agreement. Files outside every sk8r project are left to Antigravity's own permissions. By default it asks you first, but the Auto and Turbo presets ask less.
- **Commands in Antigravity's sandbox (Antigravity's behavior):** Antigravity can run commands in its own sandbox. sk8r keeps its records and locks inside `.git`, and in our test on Windows `sk8r handoff close` only worked outside the sandbox. If a sk8r command says `permission denied while writing to ...`, nothing was written. Tell the AI: "You may run this one sk8r command outside your sandbox." Or run it yourself in a terminal. If sk8r says that Git refused the project `because of its owner`, for example because the folder was made as administrator, check the owner, and [add the exception yourself](start.md#if-something-stops-you).
- **Hook launch failures, trust, and per-command cost (Antigravity's behavior):** **If the hook can't start, takes too long, or crashes, Antigravity lets file edits and delete or move commands through.** sk8r cannot make Antigravity fail closed when the hook binary is missing. Antigravity runs `PreToolUse` on every `run_command` and `PostInvocation` once per turn (it has no command-argument filter), adding roughly a third of a second per hook call on Windows. Antigravity's own settings can switch the plugin off, and Antigravity can hold back project hooks until you trust the folder; Doctor can't see either.

## Remove it

Delete `.agents/plugins/sk8r/`.

See the [Antigravity truck reference](../code/trucks/antigravity.md) for hook coverage and implementation details.
