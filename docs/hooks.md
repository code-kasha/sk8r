# Keep the briefing current when you commit

You can ask your chat to refresh the briefing when you wrap up. If you often forget, add a Git hook.
It runs just before each commit and updates the progress in the briefing from the version of the plan
you are about to commit. There is also an optional reminder for Claude Code that runs after a commit.

## Add a hook

Run `sk8r pack init --hook --dry-run` to see what will change. Then run the same command with
`--yes` in place of `--dry-run` after you approve the plan. To include the Claude Code reminder,
add `--remind claude` to both commands. Use `sk8r undo --dry-run` to see what sk8r can reverse.

Git runs the hook on Windows (with Git for Windows) and Linux. macOS testing is limited to GitHub Actions.
sk8r has yet to be tested on a real Mac.
See [where sk8r works](../README.md#where-it-works).

## Check the briefing by hand

Run `sk8r pack --check` from your project folder. If the command says the briefing is stale, run `sk8r pack`,
review the change and commit it. Run this from the records branch, usually `main`.

The [hook reference](hooks-reference.md) covers manual installation, what the hook reads and the Claude Code reminder.

## Wrap up a long chat

To get a reminder before automatic compaction, use the optional [chat length warning](context-warning.md)
for Claude Code or Codex. It runs when you submit a prompt.
If you still need to install sk8r, see [Start here](start.md#install-sk8r).
