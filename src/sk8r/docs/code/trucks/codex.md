# Codex truck

`sk8r.trucks.codex` registers the opt-in `codex` extension through `sk8r.extensions`.
It supplies a repository-local Codex hook configuration, a workflow skill, a Doctor
check, and the standalone `sk8r-codex-hook` runner. `CodexTruck` in `truck.py` holds what differs
from other tools, and the rest is shared: [shared.md](shared.md). See the [Codex setup guide](../../using/codex.md).

## Symbol map

| Symbol | File | Decision |
| --- | --- | --- |
| `HOOKS_PATH` | `config.py` | CODEX-D1 |
| `CONFIG_PATH` | `config.py` | CODEX-D4 |
| `SKILL_PATH` | `config.py` | CODEX-D1 |
| `HOOK_COMMAND` | `config.py` | CODEX-D1 |
| `PATCH_MATCHER` | `config.py` | CODEX-D2 |
| `SKILL_CONTENT` | `config.py` | CODEX-D1 |
| `HOOK_TIMEOUT_SECONDS` | `config.py` | CODEX-D1 |
| `expected_groups` | `config.py` | CODEX-D1, CODEX-D2 |
| `merge_hooks` | `config.py` | CODEX-D1 |
| `hooks_state` | `config.py` | CODEX-D1 |
| `CodexTruck` | `truck.py` | CODEX-D1, CODEX-D2, CODEX-D3 |
| `CodexTruck.read_event` | `truck.py` | CODEX-D2, CODEX-D3 |
| `CodexTruck.session_root` | `truck.py` | CODEX-D2 |
| `CodexTruck.edited_files` | `truck.py` | CODEX-D2 |
| `CodexTruck.model_names` | `truck.py` | CODEX-D2 |
| `CodexTruck.allow` | `truck.py` | CODEX-D2 |
| `CodexTruck.deny` | `truck.py` | CODEX-D2 |
| `CodexTruck.add_note` | `truck.py` | CODEX-D3 |
| `CodexTruck.find_problem` | `truck.py` | CODEX-D4 |
| `CodexTruck.doctor_notes` | `truck.py` | CODEX-D4 |
| `main` | `hook.py` | CODEX-D2, CODEX-D3 |

### CODEX-D1: Install through the project setup plan

Codex discovers `.codex/hooks.json` and repository skills under `.agents/skills/`.
Setup uses the normal snapshot and plan digest checks before writing either file.
It adds its hook groups to the existing JSON, or replaces an older copy of them, and keeps the rest
and its formatting (TRUCK-D12 in [shared.md](shared.md)). An older copy of the skill is replaced too,
and the preview says so. Doctor calls an older entry out of date when every
sk8r handler for patches still works, and broken otherwise. It works only if it starts plain `sk8r-codex-hook`: Doctor tests the program
on the PATH, so another path in the file could point to nothing, and Codex would let patches through. Up to 0.5.0, setup stopped at any entry of its own that differed, so it couldn't
update itself. `[Tested: test_setup_updates_its_own_hooks_and_keeps_the_persons_formatting]` Local mode skips the two project files.
Doctor checks the expected definitions, skill, that `sk8r-codex-hook --check` runs from a PATH folder
outside the project ([`PROG-D1`](../core/programs.md)), and committed agreement. Hook loading and trust still belong to Codex.
[Codex hooks](https://learn.chatgpt.com/docs/hooks#where-codex-looks-for-hooks) · [Codex skill discovery](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

### CODEX-D2: Check every patch target

`PreToolUse` uses Codex's `model`, `cwd`, and `tool_input.command` fields. The shared
check ([shared.md](shared.md)) reads the add, update, delete and move directives, covers both ends
of a move, and applies the agreement of the project that owns each file (TRUCK-D1). Relative patches use the
hook's working directory. Files outside the project are treated like in every other truck (TRUCK-D2):
another sk8r project follows its own agreement, and the rest is left to Codex's sandbox and approvals. The
hook accepts plain patches up to its 1 MiB JSON input limit. The active model must be an exact active
teammate match. The policy, agreement, `never_create` paths and the guard files of every tool are
protected (GUARD-D7 in [guard.md](../guard.md)), and files with hard links are refused (TRUCK-D3).
A denial uses Codex's `permissionDecision` output. A successful check leaves Codex's normal
approval flow in place. Malformed input or an unexpected runner exception returns the documented
blocking exit code 2.

The matcher covers Codex's `apply_patch` tool. Shell writes, later hook rewrites, other tools, secondary
execution environments, untrusted or disabled hooks, and hook launch failures are outside
this check. The decision is a preflight check and filesystem state can change afterward.
[Codex hook protocol](https://learn.chatgpt.com/docs/hooks#pretooluse) · [Codex patch grammar](https://github.com/openai/codex/blob/main/codex-rs/apply-patch/src/parser.rs)

### CODEX-D3: Surface a bounded read-only session summary

For startup, resume, clear, and fork, the hook injects bounded Pulse text and an open
handoff count through `SessionStart.additionalContext`. It shares the read-only summary
builder in `src/sk8r/trucks/shared/session_summary.py` with Antigravity. Each truck wraps the
summary in its own event format. After compaction, Codex sends `SessionStart` with the source `compact`, and the summary is added again, because the compacted chat may have lost it. OpenCode does the same. The summary uses the normal project state location and
skips unavailable data without writing notifications, handoffs, or lockfiles. Read
individual handoffs through the CLI when more detail is needed.
[Codex SessionStart](https://learn.chatgpt.com/docs/hooks#sessionstart)

### CODEX-D4: Doctor says when hooks are off, and what it can't see

Codex lets edits through when the hook doesn't run, so a guard that looks installed can do nothing.
Doctor runs `sk8r-codex-hook --check`, and reports `hooks = false` under `[features]` in
`.codex/config.toml`, also under its old name `codex_hooks`. Trust is kept outside the project, and
so are the person's own Codex settings. Doctor can't check those, so it always adds a note about them.
`[Tested: test_doctor_says_when_codex_hooks_are_off_and_mentions_trust]`
[Codex hooks](https://learn.chatgpt.com/docs/hooks)
