# Claude Code Truck (`sk8r.trucks.claude`)

## Summary

`sk8r.trucks.claude` connects Claude Code to sk8r through the `sk8r.extensions` entry point `claude`. Setup merges two hooks into `.claude/settings.json` and writes a workflow skill. The hooks run `sk8r-claude-hook`, which checks file edits against `sk8r.guard` (`PreToolUse`) and adds the Pulse and open handoff count to a new session (`SessionStart`).

It uses only Claude Code's documented [hooks](https://code.claude.com/docs/en/hooks), settings and skills. It has no runtime dependencies, reads no credentials and makes no network calls.

**Layout:** `config.py` (paths, skill text, settings merge), `targets.py` (which project and path a write belongs to), `hook.py` (the hook command), `setup.py` (setup plan and Doctor check), `extension.py` (registration).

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
| `SHELL_TOOLS` | `config.py` | CLAUDE-D2 |
| `AFTER_TOOL_EVENTS` | `config.py` | CLAUDE-D2 |
| `HOOK_TIMEOUT_SECONDS` | `config.py` | CLAUDE-D2 |
| `expected_groups` | `config.py` | CLAUDE-D1, CLAUDE-D2 |
| `parse_settings` | `config.py` | CLAUDE-D1 |
| `merge_settings` | `config.py` | CLAUDE-D1 |
| `guard_state` | `config.py` | CLAUDE-D2 |
| `WriteTarget` | `targets.py` | CLAUDE-D4 |
| `find_session_root` | `targets.py` | CLAUDE-D4 |
| `resolve_write_target` | `targets.py` | CLAUDE-D4 |
| `handle_pre_tool_use` | `hook.py` | CLAUDE-D3, Q1, Q2 |
| `handle_session_start` | `hook.py` | CLAUDE-D5 |
| `main` | `hook.py` | CLAUDE-D2, Q3 |
| `plan_claude_setup` | `setup.py` | CLAUDE-D1, Q4 |
| `check_claude_setup` | `setup.py` | CLAUDE-D1, CLAUDE-D2 |
| `build_claude_extension` | `extension.py` | CLAUDE-D1 |

## Conscious decisions

### CLAUDE-D1: Merge the hooks into the committed `.claude/settings.json`

- **Where:** `config.py`, `setup.py`, `extension.py`.
- **Problem:** The guard should reach everyone who clones the repository, but this file also holds the project's own settings.
- **Chosen design:** `merge_settings()` changes only command handlers whose whole command is the `sk8r-claude-hook` executable. A longer shell command that mentions it belongs to the user and stays. It keeps every other setting, the indentation, the newline style and non-ASCII text. An outdated or weakened sk8r handler is replaced, except the ones a newer sk8r added (CLAUDE-D2), and a user's handler in the same group is kept. Settings that already match are left byte for byte as they are. Invalid JSON, repeated keys, malformed hook groups and numbers that can't be rewritten exactly stop the plan instead of being guessed at. Local setup writes neither file. `[Tested: test_claude_settings_merge_keeps_user_settings]` `[Tested: test_claude_setup_applies_and_doctor_reports_disabled_guard]`
- **Ruled out:** A Claude Code plugin, which each person would have to install and enable. `.claude/settings.local.json`, which other people don't get.
- **Limits & failure modes:** A merge rewrites the JSON, so compact arrays become one item per line. Doctor reads the settings files in the project root only. It can't see `disableAllHooks` in user settings, managed settings, command-line flags, or the main checkout's local settings, which Claude Code also uses for a worktree. Claude Code reads the shared settings from the folder it starts in, so a session started in a subfolder doesn't run these hooks.

### CLAUDE-D2: Block the write when the check can't run

- **Where:** `config.py` (`expected_groups`), `hook.py` (`main`), `setup.py`.
- **Problem:** By default, Claude Code lets a tool call continue when its hook is missing, crashes or times out.
- **Chosen design:** The `PreToolUse` handler sets `onFailure: "block"`, and `main()` exits `2` on any unexpected error. An empty `args` list makes Claude Code start the executable directly, without a shell. `SessionStart` only adds context, so its failures are silent. Doctor reports `broken` when the installed guard was weakened or disabled, when `sk8r-claude-hook` isn't on `PATH` outside the project ([`PROG-D1`](../core/programs.md)) or its `--check` fails, or when the policy isn't ready. It reports those before a missing skill or other tidy-up. `[Tested: test_claude_setup_applies_and_doctor_reports_disabled_guard]` `[Tested: test_claude_hook_failures_block_writes_but_not_sessions]`
- **Shared settings:** The settings are committed, so a teammate may run an older sk8r than the one that wrote them. Shell tools, `PostToolUse` and `PostToolUseFailure` therefore get no decision instead of an error. This version doesn't install hooks for them, but setup keeps the ones a newer sk8r added, and Doctor doesn't count them as a change. Otherwise teammates on two versions would keep undoing each other's setup. Other unknown tools and events are still blocked, so setup removes sk8r hooks for those. `[Tested: test_claude_hook_failures_block_writes_but_not_sessions]` `[Tested: test_claude_setup_keeps_hooks_from_a_newer_sk8r]` `[Tested: test_claude_setup_still_replaces_hooks_that_would_fail]`
- **Ruled out:** Failing open with a warning.
- **Limits & failure modes:** This version can't tell whether a newer sk8r's hooks are complete; that version's Doctor can. The skill file has one text per version, so each version's setup still offers to replace the other's. Contributors without sk8r can't edit files through Claude Code in that repository. Claude Code older than 2.1.295 ignores `onFailure`, so there a missing hook lets the write through.

### CLAUDE-D3: Deny through the guard, and never approve on the user's behalf

- **Where:** `hook.py` (`handle_pre_tool_use`), `trucks/_guard_files.py` (`is_guard_file`, `is_same_file`).
- **Chosen design:** The hook covers `Write`, `Edit` and `NotebookEdit`. It denies a write when the target or model is missing, when the model isn't an active teammate, or when the path is protected by policy. It also protects the guard files of every tool (GUARD-D7 in [guard.md](../guard.md)), because an agent could use them to switch a guard off. Hard links to any of these files count as the files themselves. When the check passes, the hook returns `{}`, so the user's normal permission prompts still apply. `[Tested: test_claude_hook_checks_model_and_protected_paths]` `[Tested: test_claude_hook_protects_guard_files_behind_links]` `[Tested: test_claude_hook_denies_unverifiable_targets]`
- **Ruled out:** Returning `permissionDecision: "allow"`, which would skip the user's prompts. Parsing shell commands, which can't be done reliably.
- **Limits & failure modes:** Shell commands and MCP tools can still write files. Hard links to `never_create` files aren't detected, and neither is a hard link outside the project to its agreement file.

### CLAUDE-D4: The target file decides which project's agreement applies

- **Where:** `targets.py`.
- **Problem:** Claude Code can edit files outside the folder it started in: another project, a worktree, or its own plans and memory.
- **Chosen design:** The nearest parent folder with a `sk8r.toml` governs the write. `find_session_root()` finds the Git root above `CLAUDE_PROJECT_DIR`, or above the payload's `cwd` when that variable is missing. If `sk8r.toml` is gone from that root, writes inside it are denied, so deleting the policy doesn't switch the guard off or hand control to an outer project. Folders are compared by file identity, not spelling. Links between the session root and the target are denied, even when they lead to another valid project. A target outside every sk8r project gets no decision, and Claude Code's own permissions apply. Relative paths, `..`, links inside the project, and Windows names that resolve ambiguously (`.env.`, `file::$DATA`) are denied. `[Tested: test_claude_hook_uses_the_project_that_owns_the_target]` `[Tested: test_claude_hook_denies_unverifiable_targets]`
- **Ruled out:** Always using the session's project, which would apply the wrong agreement to a nested project and block Claude Code's plan and memory files.
- **Limits & failure modes:** A nested repository with its own valid, committed `sk8r.toml` governs itself. If a nested repository other than the session's loses its `sk8r.toml`, the outer project's agreement applies to it.

### CLAUDE-D5: Reuse the Antigravity truck's session summary

- **Where:** `hook.py` (`handle_session_start`).
- **Chosen design:** The bounded, read-only Pulse and handoff summary already exists in `sk8r.trucks.agy.hook`. This truck calls it and rewraps the text as `additionalContext`, so there is one implementation. `[Tested: test_claude_hook_failures_block_writes_but_not_sessions]`
- **Ruled out:** A second copy of the summary code.
- **Limits & failure modes:** One truck now depends on another. When the summary moves to a shared trucks module, import it from there.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `handle_pre_tool_use` | A trailing `[1m]`, and no other suffix, is removed from the model ID before the second lookup | Claude Code reports the context window in the ID, such as `claude-opus-4-6[1m]` |
| Q2 | `handle_pre_tool_use` | A missing `model` is denied with an update hint | Claude Code sends `model` to `PreToolUse` hooks only from 2.1.345 |
| Q3 | `main` | Reads standard input as bytes | Claude Code sends UTF-8, but Windows would decode text input with the system code page and corrupt non-ASCII paths |
| Q4 | `SKILL_CONTENT` | CRLF and LF copies both count as current | Git can check the committed skill out with CRLF on Windows |
