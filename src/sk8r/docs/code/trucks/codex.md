# Codex truck

`sk8r.trucks.codex` registers the opt-in `codex` extension through `sk8r.extensions`.
It supplies a repository-local Codex hook configuration, a workflow skill, a Doctor
check, and the standalone `sk8r-codex-hook` runner. See the [Codex setup guide](../../using/codex.md).

## Symbol map

| Symbol | File | Decision |
| --- | --- | --- |
| `build_codex_extension` | `extension.py` | CODEX-D1 |
| `HOOKS_PATH` | `config.py` | CODEX-D1 |
| `SKILL_PATH` | `config.py` | CODEX-D1 |
| `HOOK_COMMAND` | `config.py` | CODEX-D1 |
| `PATCH_MATCHER` | `config.py` | CODEX-D2 |
| `SKILL_CONTENT` | `config.py` | CODEX-D1 |
| `merge_hooks` | `config.py` | CODEX-D1 |
| `plan_codex_setup` | `setup.py` | CODEX-D1 |
| `check_codex_setup` | `setup.py` | CODEX-D1 |
| `verified_patch_paths` | `patch_paths.py` | CODEX-D2 |
| `dispatch_hook_payload` | `hook.py` | CODEX-D2, CODEX-D3 |
| `main` | `hook.py` | CODEX-D2, CODEX-D3 |

### CODEX-D1: Install through the project setup plan

Codex discovers `.codex/hooks.json` and repository skills under `.agents/skills/`.
Setup uses the normal snapshot and plan digest checks before writing either file.
It appends its hook groups to the existing JSON, preserves unrelated entries and their order,
and leaves an already-installed file byte-for-byte intact. On the first merge it reserializes
the JSON. Duplicate JSON keys, conflicting sk8r groups, and a different skill at the same path
require manual resolution. Local mode skips the two project files.
Doctor checks the expected definitions, skill, executable visibility on the current PATH
outside the project ([`PROG-D1`](../core/programs.md)), and committed agreement. Hook loading and trust still belong to Codex.
[Codex hooks](https://learn.chatgpt.com/docs/hooks#where-codex-looks-for-hooks) · [Codex skill discovery](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

### CODEX-D2: Check each patch target against one committed policy

`PreToolUse` uses Codex's `model`, `cwd`, and `tool_input.command` fields. The
nearest Git worktree anchors the policy and relative patches use the hook's working
directory. The patch reader recognizes add, update, delete, and move directives, and checks
both ends of a move. Like Codex, it treats a line that starts with a space inside an `Update File` section as text,
and an indented directive after `Add File` or `Delete File` as a real directive. It rejects
directives that would make the target uncertain, including environment selection headers, and accepts plain patches up to the hook's 1 MiB JSON input
limit. A relative path may start with `..` when the result stays inside the project and the
session's folder isn't a link. An absolute path may spell the project folder differently, such as
with a Windows short name. `..` anywhere else is denied. It checks containment, link and regular-file state, and then loads the committed
policy once for the whole patch. The active model must be an exact active teammate match.
The project `.codex/` directory, sk8r skill directory, policy, agreement, and
`never_create` paths are protected, and so are the guard files of the other tools (GUARD-D7 in [guard.md](../guard.md)). A denial uses Codex's `permissionDecision` output.
A successful check leaves Codex's normal approval flow in place. Malformed input or an
unexpected runner exception returns the documented blocking exit code 2.

The matcher covers Codex's `apply_patch` tool. Shell writes, later hook rewrites, other tools, secondary
execution environments, untrusted or disabled hooks, and hook launch failures are outside
this check. The decision is a preflight check and filesystem state can change afterward.
[Codex hook protocol](https://learn.chatgpt.com/docs/hooks#pretooluse) · [Codex patch grammar](https://github.com/openai/codex/blob/main/codex-rs/apply-patch/src/parser.rs)

### CODEX-D3: Surface a bounded read-only session summary

For startup, resume, clear, and fork, the hook injects bounded Pulse text and an open
handoff count through `SessionStart.additionalContext`. It shares the read-only summary
builder in `src/sk8r/trucks/_session_context.py` with Antigravity. Each truck wraps the
summary in its own event format. Compaction skips a fresh summary because it continues the same session. The summary uses the normal project state location and
skips unavailable data without writing notifications, handoffs, or lockfiles. Read
individual handoffs through the CLI when more detail is needed.
[Codex SessionStart](https://learn.chatgpt.com/docs/hooks#sessionstart)
