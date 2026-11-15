# Hooks and post-commit reminders

To adopt explicitly, preview `sk8r pack init --hook --remind claude --dry-run`,
then approve with `--yes` (or one terminal confirmation). `--hook` resolves Git's
hooks directory, including `core.hooksPath`, creates an executable shell wrapper
when absent, or inserts a marked stanza before the existing shell hook's final
`exit`. Existing lines are preserved. Unsupported hooks are refused with manual
integration guidance. `--remind claude` merges the packaged reminder into the
project's `.claude/settings.json`, preserving other keys and hook entries without
duplicating the identical reminder. All changes are journalled for `sk8r undo`;
files changed since adoption are left alone.

Nothing here is installed implicitly. Run `sk8r hook show` (or `--json`) for
the packaged POSIX sh wrapper and manual integration instructions. Git on Linux,
macOS and Git for Windows runs it. Install sk8r on PATH first, for example with
`uv tool install .` from a local checkout. Inspect `git config --get core.hooksPath`
and `git rev-parse --git-path hooks`; respect the configured hooks directory.
If pre-commit already exists, add the wrapper's if/else stanza before its final
exit; preserve its existing checks and failure policy. Otherwise save the wrapper
as pre-commit in that directory and make it executable on POSIX. Never overwrite
an existing hook. The wrapper always exits 0 and warns when sk8r is unavailable.

`sk8r pack --hook` reads staged settings, plan and pack only. It refreshes on the
records branch (configured, or inferred as described in the reference), including an unborn branch, when the index is free of
conflicts and the pack's working bytes exactly match its staged bytes. Unstaged
pack changes (including newline conversion) cause a warning and skip. A partially
staged plan is safe: only its staged version contributes; its working file is
untouched. All failures are advisory and exit 0.

The hook builds the pack blob with `git hash-object -w --stdin`, updates only its
entry with `git update-index --cacheinfo`, using the inherited environment and
Git's own index locking. During pre-commit this updates the index Git is committing.
This preserves other staged entries and avoids clean filters changing generated
bytes. It rechecks the original index and branch before writing, uses the safe
writer's pack-byte check, and rechecks before staging. It assumes one writer;
it is not a transaction across arbitrary filesystem writers. A staging failure
can leave a refreshed pack unstaged; review it manually. Git handles lock failures;
sk8r never removes Git locks.
With recent_commits enabled the list describes commits preceding this commit.

## Optional Claude Code adapter

`sk8r remind claude --show-config` prints a settings snippet and its destination.
Manually merge it into `.claude/settings.json`, keeping other settings and hooks.
It writes no settings. The command consumes event JSON on stdin. For example:

```json
{"hook_event_name":"PostToolUse","tool_name":"Bash","cwd":"/path/to/repo","tool_input":{"command":"git commit -m done"},"tool_response":{"stdout":"committed","stderr":"","interrupted":false}}
```

Only a supported successful PostToolUse Bash event on the records branch with a
stale pack emits JSON containing `hookSpecificOutput.hookEventName` set to
`PostToolUse` and `additionalContext` suggesting `sk8r pack`, review and a refresh
commit. It never refreshes or commits. Current packs, absent config, failures,
other tools and malformed events produce no output and exit 0.

Contract verified 2026-11-15 against Anthropic's official
[hooks reference](https://code.claude.com/docs/en/hooks#posttooluse): PostToolUse
means the tool succeeded, stdin includes tool_input and tool_response, and
hookSpecificOutput.additionalContext adds model context. Bash response fields can
vary; explicit nonzero exit_code/exitCode, isError or interrupted flags are rejected.
Unknown non-object responses are skipped. The successful event is the primary
success signal, not stdout text.

Command matching is a heuristic: only a simple `git commit ...` is recognized.
Compound commands, `git -C`, wrappers and aliases are skipped. It does not prove
that a commit happened or identify a different checkout selected by shell code.
No live Claude session was used to verify delivery.

## Portable routine for other agents

After a successful commit, run `sk8r pack --check` on the records checkout when a
configured pack exists. Exit 3 means stale: run `sk8r pack`, review the diff, then
commit the pack refresh under the project's normal approval rules. Recheck after
that commit. Exit 1 or 2 requires diagnosis; exit 0 off the records branch does
not mean a pack was checked. Finish with `sk8r status` and report any outstanding
refresh or oversized-pack warning. No Codex or T3 event integration is promised.

The generated source label matches normal `sk8r pack` on the records branch.
When the facts match, a hooked refresh and a working-tree refresh produce the
same bytes, so a subsequent `pack --check` stays current. Staged facts can still
differ from unstaged plan or settings changes.

For local installation use `uv tool install .` (Python 3.11+), then check
`sk8r --version`. After upgrading the checkout, use `uv tool install --reinstall .`.
Development uses `uv sync` and `uv run sk8r`.
