# Codex truck

`sk8r.trucks.codex` registers the opt-in `codex` extension through `sk8r.extensions`.
It supplies a repository-local Codex hook configuration, a workflow skill, a Doctor
check, and the standalone `sk8r-codex-hook` runner. `CodexTruck` in `truck.py` holds what differs
from other tools, and the rest is shared, also [the skill's text](shared.md#truck-d15-one-file-for-the-workflow-text-of-all-four-tools): [shared.md](shared.md). See the [Codex setup guide](../../using/codex.md).

## Symbol map

| Symbol | File | Decision |
| --- | --- | --- |
| `HOOKS_PATH` | `config.py` | CODEX-D1 |
| `CONFIG_PATH` | `config.py` | CODEX-D4 |
| `SKILL_PATH` | `config.py` | CODEX-D1 |
| `HOOK_COMMAND` | `config.py` | CODEX-D1 |
| `PATCH_MATCHER` | `config.py` | CODEX-D2 |
| `SHELL_MATCHER` | `config.py` | CODEX-D5 |
| `SKILL_CONTENT` | `config.py` | CODEX-D1 |
| `HOOK_TIMEOUT_SECONDS` | `config.py` | CODEX-D1 |
| `expected_groups` | `config.py` | CODEX-D1, CODEX-D2, CODEX-D5 |
| `merge_hooks` | `config.py` | CODEX-D1 |
| `hooks_state` | `config.py` | CODEX-D1, CODEX-D5 |
| `CodexTruck` | `truck.py` | CODEX-D1, CODEX-D2, CODEX-D3, CODEX-D5 |
| `CodexTruck.read_event` | `truck.py` | CODEX-D2, CODEX-D3, CODEX-D5 |
| `CodexTruck.session_root` | `truck.py` | CODEX-D2 |
| `CodexTruck.edited_files` | `truck.py` | CODEX-D2 |
| `CodexTruck.model_names` | `truck.py` | CODEX-D2 |
| `CodexTruck.command_text` | `truck.py` | CODEX-D5 |
| `CodexTruck.command_shells` | `truck.py` | CODEX-D5 |
| `CodexTruck.allow` | `truck.py` | CODEX-D2 |
| `CodexTruck.deny` | `truck.py` | CODEX-D2 |
| `CodexTruck.add_note` | `truck.py` | CODEX-D3, CODEX-D5 |
| `CodexTruck.find_problem` | `truck.py` | CODEX-D4 |
| `CodexTruck.doctor_notes` | `truck.py` | CODEX-D4 |
| `main` | `hook.py` | CODEX-D2, CODEX-D3, CODEX-D5 |

### CODEX-D1: Install through the project setup plan

Each handler has a short `statusMessage` so the person can identify its job in `/hooks`.
Installing a new package leaves existing hook files alone. Setup recognizes the old untitled handlers,
previews the refresh and warns that changed hooks need trust again. Only Codex and the person manage trust.
Unexpected sk8r titles count as changed. A non-text, non-null title anywhere makes the file unusable.

Codex discovers `.codex/hooks.json` and repository skills under `.agents/skills/`.
Setup uses the normal snapshot and plan digest checks before writing either file.
It adds its hook groups to the existing JSON, or replaces an older copy of them, and keeps the rest
and its formatting (TRUCK-D12 in [shared.md](shared.md)). An older copy of the skill is replaced too,
and the preview says so. Doctor calls an older entry out of date when every
sk8r handler for patches still works (including write-only configs from earlier sk8r versions) and `SessionStart` matches an entry written by this or an earlier sk8r version, and broken otherwise (including any modified `SessionStart` or unexpected hook event). It works only if it starts plain `sk8r-codex-hook`: Doctor tests the program
on the PATH, so another path in the file could point to nothing, and Codex would let patches through. Up to 0.5.0, setup stopped at any entry of its own that differed, so it couldn't
update itself. `[Tested: test_setup_updates_its_own_hooks_and_keeps_the_persons_formatting]` `[Tested: test_codex_legacy_write_only_hooks_report_outdated_and_upgrade_cleanly]` Local mode skips the two project files.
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
approval flow in place. Malformed input or an unexpected runner exception before a tool runs returns blocking exit code 2.

The patch matcher covers Codex's `apply_patch` tool. Later hook rewrites, other tools, secondary
execution environments, untrusted or disabled hooks, and hook launch failures are outside
this check. The decision is a preflight check and filesystem state can change afterward.
[Codex hook protocol](https://learn.chatgpt.com/docs/hooks#pretooluse) · [Codex patch grammar](https://github.com/openai/codex/blob/main/codex-rs/apply-patch/src/parser.rs)

### CODEX-D3: Surface a bounded read-only session summary

For startup, resume, clear, and fork, the hook injects bounded Pulse text, an open
handoff count, and any uncommitted rule drift through `SessionStart.additionalContext`. It shares the read-only summary
builder in `src/sk8r/trucks/shared/session_summary.py` with Antigravity. Each truck wraps the
summary in its own event format. After compaction, Codex sends `SessionStart` with the source `compact`, and the summary is added again, because the compacted chat may have lost it. OpenCode does the same. The summary uses the normal project state location and
skips unavailable data without writing notifications, handoffs, or lockfiles (only `guard-watch.json` is stored by `RuleWatch`). Read
individual handoffs through the CLI when more detail is needed.
[Codex SessionStart](https://learn.chatgpt.com/docs/hooks#sessionstart)

### CODEX-D4: Doctor says when hooks are off, and what it can't see

Codex lets edits and commands through when the hook doesn't run, so a guard that looks installed can do nothing.
Doctor runs `sk8r-codex-hook --check`, and reports `hooks = false` under `[features]` in
`.codex/config.toml`, also under its old name `codex_hooks`. Trust is kept outside the project, and
so are the person's own Codex settings. Doctor can't check those, so it always adds a note about them.
Codex rejected the whole hook file for numeric `async = 1` or a floating-point timeout
even though Python compares these equal to `True` and an integer. Setup validates the
merged handlers before writing. Doctor also checks the feature table and both switch types.
[Tested: test_invalid_json_types_disable_the_whole_codex_hook_file]
`[Tested: test_doctor_says_when_codex_hooks_are_off_and_mentions_trust]`
[Codex hooks](https://learn.chatgpt.com/docs/hooks)

### CODEX-D5: Check `Bash` commands with three Windows shell readings and async `PostToolUse` rule watch

- **Where:** `config.py` (`SHELL_MATCHER`, `expected_groups`, `hooks_state`), `truck.py` (`CodexTruck`, `command_text`, `command_shells`, `add_note`).
- **Decision (2026-12-25):**
  - `CodexTruck` inherits from `StandardTruck`. `expected_groups()` adds `PreToolUse` on `^Bash$` and an async `PostToolUse` (`"async": True`) on `^Bash$`. Per [Codex hooks](https://learn.chatgpt.com/docs/hooks), shell and `exec_command` calls arrive as `tool_name: "Bash"` with `tool_input.command` and `cwd`.
  - **Shell language:** Codex reports `tool_name: "Bash"` on every OS without naming the shell, and on Windows it may run PowerShell, Git Bash, or `cmd`. `command_shells()` therefore returns `("powershell", "bash", "cmd")` on Windows (`sys.platform == "win32"`) — where PowerShell is the primary reading, any definite refusal (`protected_command_target`) from any reading counts, and an unclear refusal from the secondary Bash or `cmd` readings counts only when `has_risky_command()` finds a delete, move, or hidden-text runner in that shell — and `("bash",)` on Linux and macOS. This avoids false positives on everyday PowerShell syntax like `foreach ($x in ...)`, `if ($LASTEXITCODE -ne 0)`, and `$($_.Name)` while still stopping real and obfuscated Bash and `cmd` deletes (`del/q`, `rd/s/q`, `d^el`).
  - **Non-destructive rule-change notes:** On `PostToolUse`, `add_note()` exits `0` with `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": note}}` (never exit `2` or `decision: "block"`, which per Codex docs would replace the tool's output).
  - **Upgrades and trust:** Upgrading from write-only `.codex/hooks.json` adds the `^Bash$` hooks cleanly while preserving user hooks and formatting; Codex requires the person to trust any new or modified hook again before it runs.
  - `[Tested: test_codex_checks_bash_commands_on_windows_and_posix]` `[Tested: test_codex_windows_dual_shell_allows_harmless_powershell_and_stops_bash_deletes]` `[Tested: test_codex_post_tool_use_adds_context_at_exit_zero_without_replacing_output]` `[Tested: test_codex_legacy_write_only_hooks_report_outdated_and_upgrade_cleanly]` `[Tested: test_every_truck_matches_on_bash_commands_on_linux]` `[Tested: test_every_truck_matches_on_powershell_commands_on_windows]` `[Tested: test_every_truck_delivers_rule_change_notes_without_replacing_output]`
- **Ruled out:** Reading Windows Codex commands only as Bash (which would miss `Remove-Item`, `Move-Item`, `FileSystem::`, and `rd`), or using exit `2` on `PostToolUse`.
- **Limits & failure modes:** Codex `PreToolUse` has tool-name regex matchers only (no argument filter), so every `Bash` call pays one hook start (about 308 ms before and 223 ms after, median of six standalone Windows calls per event using Python with bytecode writes disabled). Time varies with the machine and installation.

### Live checks with Codex CLI 0.180.0

The CLI and its app server used a local provider returning scripted tool calls in disposable
Git projects. The actual Codex runtime applied the patches and ran the commands.
The desktop UI and macOS were not exercised.

- Windows setup, PATH and trust worked. A protected patch was denied in `codex exec`.
  With both `hooks = true` and `codex_hooks = false`, hooks ran. A changed timeout
  made the patch hook show as `modified` in `hooks/list` and it was skipped. No
  configuration warning appeared on that turn. Recheck trust after setup.
- The payload preserved a relative patch path and the configured model slug.
  An `exec_command` call arrived as `Bash` with the command text and the actual requested
  subfolder as `cwd`. PowerShell 7 ran without a shell identifier in the input.
  The async note appeared once alongside the output. After manual compaction one
  `SessionStart` with source `compact` restored the project notes.
- Empty hook replies preserved approval requests for a command and a patch under
  `untrusted`. A missing executable, exit 1 or a 15-second timeout allowed both
  operations under full access with approvals set to `never`. A structured denial
  and an unavailable hook have different outcomes.

For a sibling file outside writable roots, the Linux app server under WSL gave these
results. The harness declined every approval request. Granular mode disabled sandbox
and rules approvals. The full-access row also matched Windows with trusted hooks.

| Sandbox | on-request | never | untrusted | granular |
| --- | --- | --- | --- | --- |
| workspace-write | asked | refused | asked | refused |
| read-only | asked | refused | asked | refused |
| danger-full-access | wrote | wrote | asked | wrote |

In a separate Linux workspace-write trial under `/tmp`, the sibling was in a writable
root. Both `on-request` and `never` wrote without asking. A Git boundary alone does
not constrain Codex's sandbox.

## Guard explanations

PreToolUse keeps the identifier in `permissionDecisionReason` within 500 characters. Unexpected check failures use stderr and exit 2. Launch failures can still let a call through.

See the [shared identifier contract](shared.md#truck-d14-explain-a-refusal-inside-the-clients-reason-field).
