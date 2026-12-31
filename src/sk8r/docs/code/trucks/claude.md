# Claude Code Truck (`sk8r.trucks.claude`)

## Summary

`sk8r.trucks.claude` connects Claude Code to sk8r through the `sk8r.extensions` entry point `claude`. Setup merges hook groups into `.claude/settings.json` and writes a workflow skill. The hooks run `sk8r-claude-hook`, which checks file edits and filtered delete/move shell commands (`PreToolUse`), runs a background rule-file change check after shell commands (`PostToolUse`, `PostToolUseFailure`), and adds the Pulse, open handoff count, and any uncommitted rule drift to a new session (`SessionStart`).

It uses only Claude Code's documented [hooks](https://code.claude.com/docs/en/hooks), settings and skills. It has no runtime dependencies, reads no credentials and makes no network calls.

**Layout:** `config.py` (paths, settings merge), `truck.py` (`ClaudeTruck`, everything that differs from other tools), `hook.py` (starts the hook program). The rest is shared by all trucks, also [the skill's text](shared.md#truck-d15-one-file-for-the-workflow-text-of-all-four-tools): [shared.md](shared.md).

## Minimal runnable example

```python
from sk8r.core.connection import CoreConnection
from sk8r.trucks.claude import build_claude_extension

connection = CoreConnection()
assert connection.register(build_claude_extension())
print(connection.run_command("claude-info", ()))
```

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `SETTINGS_PATH` | `config.py` | CLAUDE-D1 |
| `LOCAL_SETTINGS_PATH` | `config.py` | CLAUDE-D3 |
| `SKILL_DIR` | `config.py` | CLAUDE-D3 |
| `SKILL_PATH` | `config.py` | CLAUDE-D1 |
| `MANAGED_FILES` | `config.py` | CLAUDE-D3 |
| `SKILL_CONTENT` | `config.py` | CLAUDE-D1, Q4 |
| `HOOK_COMMAND` | `config.py` | CLAUDE-D2 |
| `WRITE_TOOL_MATCHER` | `config.py` | CLAUDE-D3 |
| `SHELL_TOOL_MATCHER` | `config.py` | CLAUDE-D3 |
| `BASH_COMMAND_FILTERS` | `config.py` | CLAUDE-D3 |
| `POWERSHELL_COMMAND_FILTERS` | `config.py` | CLAUDE-D3 |
| `HOOK_TIMEOUT_SECONDS` | `config.py` | CLAUDE-D2 |
| `expected_groups` | `config.py` | CLAUDE-D1, CLAUDE-D2, CLAUDE-D3 |
| `parse_settings` | `config.py` | CLAUDE-D1 |
| `merge_settings` | `config.py` | CLAUDE-D1 |
| `guard_state` | `config.py` | CLAUDE-D2 |
| `ClaudeTruck` | `truck.py` | CLAUDE-D1, CLAUDE-D2, CLAUDE-D3 |
| `ClaudeTruck.read_event` | `truck.py` | CLAUDE-D4 |
| `ClaudeTruck.edited_files` | `truck.py` | CLAUDE-D3, CLAUDE-D4 |
| `ClaudeTruck.model_names` | `truck.py` | CLAUDE-D3, Q1, Q2 |
| `ClaudeTruck.command_text` | `truck.py` | CLAUDE-D3 |
| `ClaudeTruck.allow` | `truck.py` | CLAUDE-D3 |
| `ClaudeTruck.deny` | `truck.py` | CLAUDE-D3 |
| `ClaudeTruck.add_note` | `truck.py` | CLAUDE-D3, CLAUDE-D5 |
| `ClaudeTruck.find_problem` | `truck.py` | CLAUDE-D2 |
| `main` | `hook.py` | CLAUDE-D2, Q3 |

## Conscious decisions

### CLAUDE-D1: Merge the hooks into the committed `.claude/settings.json`

- **Where:** `config.py`, `truck.py`.
- **Problem:** The guard should reach everyone who clones the repository, but this file also holds the project's own settings.
- **Chosen design:** Codex uses the same merge (TRUCK-D12 in [shared.md](shared.md)). `merge_settings()` changes only command handlers whose whole command is the `sk8r-claude-hook` executable. A longer shell command that mentions it belongs to the user and stays. It keeps every other setting, the indentation, the newline style and non-ASCII text. An outdated or weakened sk8r handler is replaced, and a user's handler in the same group is kept. Settings that already match are left byte for byte as they are. Invalid JSON, repeated keys, malformed hook groups and numbers that can't be rewritten exactly stop the plan instead of being guessed at. Local setup writes neither file. `[Tested: test_claude_settings_merge_keeps_user_settings]` `[Tested: test_claude_setup_applies_and_doctor_reports_disabled_guard]`
- **Ruled out:** A Claude Code plugin, which each person would have to install and enable. `.claude/settings.local.json`, which other people don't get.
- **Limits & failure modes:** A merge rewrites the JSON, so compact arrays become one item per line. Doctor reads the settings files in the project root only. It can't see `disableAllHooks` in user settings, managed settings, command-line flags, or the main checkout's local settings, which Claude Code also uses for a worktree. Claude Code reads the shared settings from the folder it starts in, so a session started in a subfolder doesn't run these hooks.

### CLAUDE-D2: Block the action when the check can't run

- **Where:** `config.py` (`expected_groups`, `guard_state`), `truck.py`, and TRUCK-D10 and TRUCK-D11 in [shared.md](shared.md).
- **Problem:** By default, Claude Code lets a tool call continue when its hook is missing, crashes or times out.
- **Chosen design:** Every `PreToolUse` handler sets `onFailure: "block"`, and `main()` exits `2` on any unexpected error during `PreToolUse`. An empty `args` list makes Claude Code start the executable directly, without a shell. `SessionStart`, `PostToolUse`, and `PostToolUseFailure` stay silent on unexpected failures because the command has already run or only context is being added. `guard_state()` returns `"ready"`, `"outdated"` (intact write-only guard from an earlier sk8r version), `"weakened"` (modified or stripped guard), or `"missing"`. Doctor reports `broken` for `weakened`, disabled hooks, missing `sk8r-claude-hook` on `PATH` outside the project ([`PROG-D1`](../core/programs.md)), or unready policy, and reports `tidy` for `outdated`, `missing`, or missing skill. `[Tested: test_claude_setup_applies_and_doctor_reports_disabled_guard]` `[Tested: test_claude_hook_failures_block_writes_but_not_sessions]` `[Tested: test_legacy_upgrade_doctor_distinguishes_outdated_from_weakened_and_shows_promise]`
- **Shared settings:** Because `.claude/settings.json` is committed, older sk8r versions that support the Claude hook ignore shell `PreToolUse`, `PostToolUse`, and `PostToolUseFailure` events instead of denying or erroring, while this version enforces them. Their setup keeps these hooks, and their Doctor doesn't count them as a change. This version installs the hooks itself, so its setup repairs them and removes sk8r hooks it doesn't know. `[Tested: test_claude_setup_repairs_the_write_guard_and_keeps_the_rest]` `[Tested: test_claude_setup_still_replaces_hooks_that_would_fail]`
- **Ruled out:** Failing open with a warning, or treating an untouched older sk8r version as tampered/broken.
- **Limits & failure modes:** Contributors without sk8r can't edit files or run filtered delete/move commands through Claude Code in that repository. Claude Code older than 2.1.295 ignores `onFailure`, so there a missing hook lets the action through.

### CLAUDE-D3: Deny through the guard, stop destructive commands, and notice rule changes

- **Where:** `config.py`, `truck.py`, and `edit_guard.py`, `command_guard.py`, `rule_watch.py` and `protected_files.py` in `trucks/shared/`.
- **Problem:** File-edit hooks alone leave delete/move shell commands unchecked and let shell commands silently alter `sk8r.toml`, the agreement, or `.claude/settings.json`.
- **Chosen design:**
  - **File edits:** The hook covers `Write`, `Edit` and `NotebookEdit`. It denies a write when the target or model is missing, when the model isn't an active teammate, or when the path is protected by policy or is a guard file of any tool, including hard links (GUARD-D7 in [guard.md](../guard.md)). When the check passes, it returns `{}` so the user's normal permission prompts still apply.
  - **Delete/move commands (`PreToolUse`):** Uses Claude Code's per-handler `"if"` filters (`BASH_COMMAND_FILTERS` and `POWERSHELL_COMMAND_FILTERS`, proven on Claude Code 2.1.358) so ordinary commands pay zero hook cost. Claude Code splits compound commands and strips `timeout`, `time`, `nice`, `nohup`, `stdbuf`, `command`, `builtin`, and `noglob` (and canonicalizes PowerShell cmdlet aliases), but does not strip `sudo`, `env`, flagged `xargs`, `exec`, `ionice`, or `start`; the filter list therefore includes those unstripped wrappers, `rg --pre`, `trap`, `find -ok`, `.exe` names on Windows, and targeted `git` subcommand patterns (`rm`, `mv`, `worktree remove`, `submodule foreach`, `rebase -x`/`--exec`) and Git and `gh` nicknames so harmless `git` commands still pay zero hook starts. Delegates to `sk8r.guard.commands.check_command()` with no Git subprocess and no full policy load, blocking commands targeting the project folder, its Git history, owner-managed files, other sk8r projects, or unclear targets. `[Tested: test_claude_filters_cover_git_rg_start_wrappers_and_upgrade_0_6_0]`
  - **Rule-change notice (`PostToolUse` & `PostToolUseFailure`):** Runs asynchronously (`asyncRewake: true`) on `Bash|PowerShell` via `sk8r.guard.watch.check_rule_changes()`. If `sk8r.toml`, the agreement, or a file in `GUARD_FILES` changed, appeared, or disappeared, it exits `2` with a short non-accusing message on stderr so Claude tells the user. `SessionStart` records the baseline in `resolve_state_dir()` and notes if `sk8r.toml` or the agreement still differ from `HEAD`.
  - **Honest promise:** The setup preview shows what the guard does and doesn't do before the user applies it (TRUCK-D7 in [shared.md](shared.md)). `[Tested: test_claude_hook_checks_model_and_protected_paths]` `[Tested: test_claude_hook_protects_guard_files_behind_links]` `[Tested: test_claude_hook_denies_unverifiable_targets]` `[Tested: test_pre_tool_use_checks_commands_without_git]` `[Tested: test_commands_protect_the_guard_files_of_every_tool]` `[Tested: test_post_tool_use_and_session_start_notices]`
- **Ruled out:** Returning `permissionDecision: "allow"`, which would skip the user's prompts. Running a synchronous `PreToolUse` hook on every shell command without `"if"` filters.
- **Limits & failure modes:** Scripts, Python one-liners, unusual commands, and MCP tools can still bypass the pre-command filter and modify or delete files; the post-command notice only watches `sk8r.toml`, the agreement, and `GUARD_FILES`. Files with hard links can't be edited (TRUCK-D3 in [shared.md](shared.md)).

### CLAUDE-D4: The target file decides which project's agreement applies

- **Where:** `truck.py` (`ClaudeTruck.read_event`), `trucks/shared/targets.py`.
- **Chosen design:** This began here and is now shared by all trucks (TRUCK-D1 and TRUCK-D2 in [shared.md](shared.md)). For Claude Code, the session's folder is `CLAUDE_PROJECT_DIR`, or the payload's `cwd` when that variable is missing. Paths must be absolute. A target outside every sk8r project gets no decision, and Claude Code's own permissions apply. `[Tested: test_claude_hook_uses_the_project_that_owns_the_target]` `[Tested: test_claude_hook_denies_unverifiable_targets]`
- **Ruled out:** Always using the session's project, which would apply the wrong agreement to a nested project and block Claude Code's plan and memory files.

### CLAUDE-D5: Use the shared session summary

- **Where:** `truck.py` (`ClaudeTruck.add_note`).
- **Chosen design:** The summary comes from `trucks/shared/session_summary.py` (TRUCK-D6 in [shared.md](shared.md)), and this truck wraps it as `additionalContext`. `[Tested: test_claude_hook_failures_block_writes_but_not_sessions]`

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `ClaudeTruck.model_names` | A trailing `[1m]`, and no other suffix, is removed from the model ID before the second lookup | Claude Code reports the context window in the ID, such as `claude-opus-4-6[1m]` |
| Q2 | `ClaudeTruck.model_names` | A missing `model` is denied with an update hint | Claude Code sends `model` to `PreToolUse` hooks only from 2.1.345 |
| Q3 | `main` | Reads standard input as bytes | Claude Code sends UTF-8, but Windows would decode text input with the system code page and corrupt non-ASCII paths |
| Q4 | `SKILL_CONTENT` | CRLF and LF copies both count as current | Git can check the committed skill out with CRLF on Windows |

## Guard explanations

PreToolUse keeps the identifier in `permissionDecisionReason`. Unexpected check failures use stderr and exit 2. Rule-change notices retain their existing delivery.

See the [shared identifier contract](shared.md#truck-d14-explain-a-refusal-inside-the-clients-reason-field).
