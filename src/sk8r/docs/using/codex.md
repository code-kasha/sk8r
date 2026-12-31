# Set up sk8r for Codex

The Codex truck adds patch checks against the committed sk8r agreement, delete/move command checks, an async notice when a command changes the project's rule files, a session-start summary, and a project workflow skill.

> **What the guard does:** It checks file edits before they happen. It stops the usual commands that would delete or move your project or its Git history. If another command changes your project's rules, your AI is told to let you know.
>
> **What stays your responsibility:** The guard can be bypassed. A script or an unusual command can still change or delete your files, and the guard may not notice. Watch what your AI runs, and keep a backup outside the project. It's a helmet, not a wall.

Use an installed sk8r build that includes the `codex` extension and a Codex client with project hook support.

## Preview and install

From the root of a Git working tree, run:

```sh
sk8r --ext codex setup plan --mode project --json
```

Review the full plan. It can change the project setup files and add sk8r entries to
`.codex/hooks.json` (`PreToolUse` for `apply_patch` and `Bash`, async `PostToolUse` for `Bash`, and `SessionStart`). It also installs `.agents/skills/sk8r-codex/SKILL.md`. Setup keeps your hooks and tries to preserve
indentation and line endings. Setup can reformat JSON. Run setup again after updating sk8r, to refresh its entries. Use the `plan_digest`
from your preview in place of `PLAN_DIGEST`.

```sh
sk8r --ext codex setup apply --mode project --yes --expect-digest PLAN_DIGEST
sk8r --ext codex ext run codex-info
```

Commit a valid `sk8r.toml` and the agreement it names, usually `AGENTS.md`.
Under `[teammates]`, include the active Codex model slug as a teammate key or as
its `model` value. If setup changed the policy, review and commit those changes before
running Doctor.

```sh
sk8r --ext codex doctor
sk8r-codex-hook --check
```

Install sk8r outside the project, and launch Codex with its scripts on the PATH. Trust the project
configuration, then review and trust the hook definitions in Codex. Use `/hooks` in
the CLI or **Settings > Hooks** in the desktop app.
The list shows four entries: **sk8r: checking file edits**, **sk8r: checking shell commands**, **sk8r: watching rule files** and
**sk8r: loading project notes**. Each one starts the same small program, `sk8r-codex-hook`. Look at them before you trust them.
Doctor can't see whether you trusted them, so it reminds you each time.
**Trust them again whenever setup changes them.** Codex skips a new or changed hook until you do, and patches or commands go unchecked meanwhile.
[Codex hook trust](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)

Before a patch, the hook also refuses changes to the guard files of Codex, Claude Code, Antigravity
and OpenCode. Make those changes yourself. A file inside a nested sk8r project follows that project's
agreement, and files with hard links can't be edited.

## Who owns the project folder on Windows

Codex can run commands as its own Windows user, inside its sandbox. Git and sk8r refuse a project that belongs to somebody else
("because of its owner"), so one of you is always locked out: you, if Codex created the project, or sk8r inside Codex, if you did.
If you're the one, the guard blocks every edit with `[guard.no_git_baseline]`.

**Tell Git once that both of you may work there.** Do it yourself, in your own terminal, for each project you trust:

```sh
git config --global --add safe.directory C:/path/to/project
```

Use the full path with forward slashes, and never `*`. For a new project, also create the folder and run `git init` yourself.

Codex's sandbox also protects `.git`, where sk8r keeps its records. `permission denied while writing to ...` means that nothing was
written. Let Codex run that one sk8r command outside the sandbox.

## Work across sessions

When a session opens, and after Codex compacts a chat, the hook surfaces the current Pulse, how many
handoffs are open, and any uncommitted drift in `sk8r.toml` or the agreement. Run `sk8r handoff list` and `sk8r handoff read <id>` to inspect
the next steps and references. The `sk8r-codex` skill covers picking up and leaving
handoffs. See the [handoff guide](handoff.md).

When Codex uses `apply_patch`, the truck checks every target, including both ends of a
move. When Codex runs a shell command (`Bash`), the hook checks delete and move targets before the command runs — reading the command as Bash on Linux/macOS, and as PowerShell, Bash, and `cmd` on Windows because Codex reports `Bash` without naming the shell. It stops commands targeting the project folder, its Git history, the home folder, `sk8r.toml`, the agreement, any tool's guard files, or another sk8r project.

After each `Bash` command, an async `PostToolUse` hook compares the rule and guard files against the last known state and adds `additionalContext` (exit `0`, never replacing the command's output) if anything changed. Codex's normal permissions still apply.

## Choices and boundaries

Only what is special to this tool. The rest is the same in every tool: [what the guard stops, and whose choice the rest is](choices.md).

- **Files outside sk8r projects (sk8r's choice + Codex's sandbox):** A file in another sk8r project follows that project's agreement. Files outside every sk8r project are left to Codex's own sandbox and approvals. A sibling file may already be writable, for example under `/tmp` on Linux. Even with workspace-write, Codex can patch it without asking. Outside writable roots, workspace-write with `on-request` asked for approval and `never` refused the patch in our CLI test. Full access allowed it without asking in both modes. The untrusted approval policy still asked.
- **Hook launch failures and trust (Codex's behavior):** **If Codex can't start `sk8r-codex-hook`, or the hook exits with code 1 or times out, Codex lets file edits and delete or move commands through without a check.** Run Doctor after any change to your setup. Hooks that you haven't trusted don't run, and your own Codex settings can switch hooks off; Doctor can't see either.
- **Every `Bash` call and Windows shell ambiguity (Codex's behavior):** Codex `PreToolUse` has no command-argument filter, so every `Bash` call starts the hook (a few hundred milliseconds in our Windows test). On Windows, checking PowerShell, Bash, and `cmd` syntax can occasionally stop multi-line PowerShell here-strings (`@'...'@` / `@"..."@`) whose text mentions delete or move commands (such as test scripts piped to `python -`), because Bash and `cmd` do not recognize PowerShell here-strings. Single-quoted text containing `cmd` operators next to a delete or move name (such as `git commit -m 'rename | move . to x'`) can also be stopped, because `cmd` does not treat single quotes as quoting.

## Remove it

Delete the `sk8r-codex-hook` entries from `.codex/hooks.json`, and delete `.agents/skills/sk8r-codex/`.

See the [Codex truck reference](../code/trucks/codex.md) for the design decisions.
