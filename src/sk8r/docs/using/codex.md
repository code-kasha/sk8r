# Set up sk8r for Codex

The Codex truck adds a session-start summary, patch checks against the committed sk8r
agreement, and a project workflow skill. Use an installed sk8r build that includes the
`codex` extension and a Codex client with project hook support.

## Preview and install

From the root of a Git working tree, run:

```sh
sk8r --ext codex setup plan --mode project --json
```

Review the full plan. It can change the project setup files and add sk8r entries to
`.codex/hooks.json`. It also installs `.agents/skills/sk8r-codex/SKILL.md`. Your own hooks and
formatting stay as they are. Run setup again after updating sk8r, to refresh its entries. Use the `plan_digest`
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
configuration, then review and trust the two hook definitions in Codex. Use `/hooks` in
the CLI or **Settings > Hooks** in the desktop app.
Doctor can't see whether you trusted them, so it reminds you each time.
**Trust them again whenever setup changes them.** Codex skips a changed hook until you do, and patches go unchecked meanwhile.
[Codex hook trust](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)

Before a patch, the hook also refuses changes to the guard files of Codex, Claude Code, Antigravity
and OpenCode. Make those changes yourself. A file inside a nested sk8r project follows that project's
agreement, and files with hard links can't be edited.

## Work across sessions

When a session opens, and after Codex compacts a chat, the hook surfaces the current Pulse and how many
handoffs are open. Run `sk8r handoff list` and `sk8r handoff read <id>` to inspect
the next steps and references. The `sk8r-codex` skill covers picking up and leaving
handoffs. See the [handoff guide](handoff.md).

When Codex uses `apply_patch`, the truck checks every target, including both ends of a
move. A denial identifies the path or policy issue. Codex's normal permissions still apply.

## What it doesn't cover

- **The Codex guard checks file edits only.** Shell commands, MCP tools and other tools that write files aren't checked. [Codex tool coverage](https://learn.chatgpt.com/docs/hooks#tool-coverage)
- If Codex can't start `sk8r-codex-hook`, for example because it isn't on the PATH, Codex doesn't block the patch. Run Doctor after any change to your setup.
- Hooks that you haven't trusted don't run, and your own Codex settings can switch hooks off. Doctor can't see either.
- A file in another sk8r project follows that project's agreement. Files outside every sk8r project are left to Codex's own sandbox and approvals. With full access, Codex doesn't ask.

## Remove it

Delete the `sk8r-codex-hook` entries from `.codex/hooks.json`, and delete `.agents/skills/sk8r-codex/`.

See the [Codex truck reference](../code/trucks/codex.md) for the design decisions.
