# Set up sk8r for Antigravity

Use the `antigravity` extension to add sk8r’s file-edit checks and session-start summary to a project.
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

Doctor compares the installed files with the versions shipped in your sk8r build, runs
`sk8r-antigravity-hook --check`, and checks the committed policy and agreement. If plugin files differ, review a fresh
setup plan before applying updates. Confirm that Antigravity has loaded the plugin and can
run its hook in the client’s environment before relying on it.

**sk8r can only say no when Antigravity can hear it.** If the hook can't start, Antigravity lets edits through.
Run Doctor after every change to your setup.

## What to expect in a session

For covered file-edit tools, the hook denies writes when it cannot determine a single safe target or the client
omits the model identity. It also denies writes to the installed plugin directory and to the guard files
of Claude Code, Codex and OpenCode, and checks
named models against the project’s active teammates. A file inside a nested sk8r project follows that project's agreement, and files with hard links
can't be edited. When the client explicitly reports
`auto`, a write that passes the path and policy checks still needs approval.

At session start, the plugin can surface the project’s Pulse and open handoff count.
Use the [handoff guide](handoff.md) to read the next steps and references for a specific handoff.

## What it doesn't cover

- **The Antigravity guard checks file edits only.** Shell commands, MCP tools and tools that delete, move or rename files aren't checked.
- If the hook can't start, takes too long or crashes, Antigravity lets the edit through.
- A file in another sk8r project follows that project's agreement. Files outside every sk8r project are left to Antigravity's own permissions. By default it asks you first, but the Auto and Turbo presets ask less.
- Antigravity's own settings can switch the plugin off, and Antigravity can hold back project hooks until you trust the folder. Doctor can't see either.

## Remove it

Delete `.agents/plugins/sk8r/`.

See the [Antigravity truck reference](../code/trucks/antigravity.md) for hook coverage and implementation details.
