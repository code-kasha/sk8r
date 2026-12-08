# Hooks and reminders reference

## Add it by hand

`sk8r hook show` prints the shell wrapper and instructions. Use `--json` for the same information as data.
Make sure sk8r is on PATH so Git can find it. Inspect `git config --get core.hooksPath`
and `git rev-parse --git-path hooks`; respect the configured hooks directory.
Ask your AI to show the proposed change before it writes the hook. If pre-commit already exists, have the AI add
the wrapper's if/else stanza before its final exit and preserve its existing checks and failure policy. Otherwise
have it save the wrapper as pre-commit in that directory and make it executable on POSIX. Never overwrite an
existing hook. The wrapper always exits 0 and warns when sk8r is unavailable.

## What the hook uses

`sk8r pack init --hook` respects `core.hooksPath`. It adds a marked block before the final `exit`
in a supported shell hook, creates a wrapper if there is none, or gives manual instructions for
other hooks. `--remind claude` adds the reminder to `.claude/settings.json`, preserving other
settings and hook entries. sk8r keeps undo history for these changes.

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

## Chat length settings

Use `sk8r context install claude|codex` or `sk8r context remove claude|codex` in a Git project. Both take
`--project <directory>`, `--dry-run` and `--yes`. Changes are recorded for `sk8r undo`. Claude Code uses
`.claude/settings.local.json` and Codex uses `.codex/hooks.json`. The synchronous `UserPromptSubmit` hook has a
one-second host timeout. It exits successfully with a fixed `systemMessage` or empty output. See the
[guide](context-warning.md) for Codex's project and hook approvals.

To supply a compaction point in `sk8r.toml`, use the tool (`claude` or `codex`) and the exact model ID.
Each value is a positive integer token count. Quote model IDs that contain dots.

```toml
[context.compaction_tokens.codex]
"gpt-6.2-sol" = 450000
```

The hook prefers a tool's setting or recorded window with a known rule, then this explicit project setting.
It falls back to a learned point, the bundled model estimate, and finally 100,000 tokens. The warning threshold
is 75% of the selected point.

`sk8r context observed [--tool claude|codex] [--json]` reports aggregate observations. It and installation scan
bounded tails from up to 64 recently modified transcripts per tool for automatic compactions from the last 30 days.
The cache retains only a hashed profile key, the lowest of at least three comparable observations, and its expiry.
Comparisons use the model and runtime, including the window when the tool records it. Claude Code transcripts
without a window are grouped by project and entry point. Tool version is reported separately. At prompt time,
the hook reads the current transcript and the private cache. Other transcripts are scanned only during refresh.

## Optional Claude Code adapter

`sk8r remind claude --show-config` prints a settings snippet and its destination.
Ask your AI to propose the merge into `.claude/settings.json`, keeping other settings and hooks. Review it before
the AI writes it.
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
