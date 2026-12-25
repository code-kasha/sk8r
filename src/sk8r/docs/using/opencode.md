# Set up sk8r for OpenCode

The `opencode` extension connects OpenCode v2 to sk8r: it checks file edits against the committed agreement before they happen, and adds a short read-only summary of the project's Pulse and open handoffs at session start and after compaction.

You need OpenCode v2 (verified on `v2.6.7`) and an installed sk8r build that includes the `opencode` extension. `sk8r-opencode-hook` must be on the `PATH` of the shell or app that starts OpenCode.

The project owner must also prepare and commit an [agreement](setup.md#check-the-project-agreement): `[agents]` and `[teammates]` in `sk8r.toml`, plus the agreement file. Under `[teammates]`, list the active OpenCode model as `provider/model` (for example `opencode/deepseek-v4.1-flash-free`) or by its bare model ID. With `provider/model`, only that provider is accepted. If the model's own name contains a slash, write all of it, provider first.

## Preview and install

Run these from the repository root:

```sh
sk8r --ext opencode setup plan --mode project --json
```

Review the plan. Setup writes `.opencode/plugins/sk8r.js` and `.opencode/skills/sk8r/SKILL.md`. It never modifies `opencode.json` or `opencode.jsonc`, so your existing OpenCode settings stay untouched. Copy the `plan_digest` from the preview and use it in place of `PLAN_DIGEST`:

```sh
sk8r --ext opencode setup apply --mode project --yes --expect-digest PLAN_DIGEST
```

Commit the result, including any change to `sk8r.toml`. Then verify it:

```sh
sk8r --ext opencode doctor
sk8r-opencode-hook --check
```

**Everyone who uses OpenCode in this repository now needs `sk8r-opencode-hook` on `PATH`, installed outside the project.** If the hook cannot run, the plugin blocks file edits.

Local setup (`--mode local`) writes no OpenCode project files.

## What to expect in a session

- **Session start and compaction:** The plugin adds a short reference note with the current Pulse and open handoff count. Run `sk8r handoff list` and `sk8r handoff read <id>` for full details.
- **File edits:** Before OpenCode runs `write`, `edit`, `patch`, `apply_patch`, or `multiedit`, the plugin checks that:
  - the active model matches an active teammate in the committed `sk8r.toml`, by its `model` or its short name
  - the target is not `sk8r.toml`, the agreement file, a `never_create` match, or a hard-linked / non-regular file
  - the target is not under `.opencode/plugin/`, `.opencode/plugins/`, `.opencode/skills/sk8r/`, or any `opencode.json` / `opencode.jsonc` file at any depth
  - the target is not a guard file of Claude Code, Codex or Antigravity
- When an edit passes, OpenCode's own permission prompts still apply.

## What it doesn't cover

- **The OpenCode guard checks file edits only.** Shell commands (`shell`), MCP tools outside the `edit` permission umbrella, and direct non-edit writers (`generate_image`, `generate_video`, or `Bun.write` under `full_codemode`) can still write files.
- Global OpenCode settings and plugins under `~/.config/opencode/` are outside the repository guard.
- OpenCode v1 is not supported; OpenCode v2's default `{ id, setup }` plugin loader is required.
- A file in another sk8r project follows that project's agreement. Files outside every sk8r project are left to OpenCode, and **by default OpenCode edits them without asking**. To be asked, add this rule to `permissions` in your `opencode.json`: `{ "action": "external_directory", "resource": "*", "effect": "ask" }`. [OpenCode permissions](https://opencode.ai/docs/permissions)
- On native Windows, POSIX-style `/c/...` or `/mnt/c/...` paths are rejected conservatively.

## Remove it

Delete `.opencode/plugins/sk8r.js` and `.opencode/skills/sk8r/`.

See the [OpenCode truck reference](../code/trucks/opencode.md) for the design decisions.
