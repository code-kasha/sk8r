# Set up sk8r for Claude Code

The `claude` extension adds two things to a project: a check before Claude Code edits a file, and a short summary of the project's Pulse and open handoffs when a session starts.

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

**Everyone who uses Claude Code in this repository now needs sk8r installed.** If `sk8r-claude-hook` can't run, Claude Code blocks file edits.

Local setup (`--mode local`) skips the Claude Code files.

## What to expect in a session

Before Claude uses `Write`, `Edit` or `NotebookEdit`, the hook checks:

- the model is an active teammate in the committed `sk8r.toml`
- the file isn't `sk8r.toml`, the agreement file, or a `never_create` match
- the file isn't a guard file: the project settings, hooks, plugins or sk8r skills of Claude Code, Codex, Antigravity or OpenCode. Changing those could switch a check off

A denied edit tells Claude why, and usually what to do next. When an edit passes, Claude Code's normal permission prompts still apply.

To change `.claude/settings.json` yourself, edit it in your own editor.

## What it doesn't cover

- **Start Claude Code in the repository's root folder.** Claude Code only loads the shared project settings from the folder it starts in, so a session started in a subfolder runs without the check.
- Shell commands and MCP tools can still write files. The hook only sees Claude Code's file-edit tools.
- Files that don't belong to a sk8r project, such as Claude's own plans and memory, aren't checked.
- Doctor reads the settings files in the project's root folder. It can't see `disableAllHooks` in your user settings, on the command line, or in the main checkout when you work in a worktree.

## Remove it

Delete the two `sk8r-claude-hook` entries from `.claude/settings.json`, and delete `.claude/skills/sk8r/`.

See the [Claude Code truck reference](../code/trucks/claude.md) for the design decisions.
