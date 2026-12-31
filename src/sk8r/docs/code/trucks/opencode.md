# OpenCode Truck (`sk8r.trucks.opencode`)

## Summary

`sk8r.trucks.opencode` connects OpenCode v2 to sk8r through the `sk8r.extensions` entry point `opencode`. Setup writes a thin project-local JavaScript plugin (`.opencode/plugins/sk8r.js`) and a workflow skill (`.opencode/skills/sk8r/SKILL.md`), leaving any existing `opencode.json` or `opencode.jsonc` untouched. The plugin filters obviously harmless shell commands in JavaScript and delegates all file-edit, command-guard, rule-watch, and session-context decisions to the standalone `sk8r-opencode-hook` Python entry point.

Verified against **OpenCode `v2.6.7`** on 2026-12-25 using only OpenCode's official documented [plugins](https://opencode.ai/docs/plugins), [server plugin hooks](https://opencode.ai/docs/build/plugins/server), [tools](https://opencode.ai/docs/tools), [skills](https://opencode.ai/docs/skills), and [configuration](https://opencode.ai/docs/config) surfaces, and checked against [opencode.ai/legal](https://opencode.ai/legal) (open-source local CLI; no private endpoints, no credential collection, no network calls).

**Layout:** `config.py` (paths, constants), `plugin_js.py` (JS plugin template and fast pre-filter), `truck.py` (`OpenCodeTruck`, everything that differs from other tools), `doctor.py` (OpenCode settings that switch the plugin off), `hook.py` (starts the `sk8r-opencode-hook` program). The rest is shared by all trucks, also [the skill's text](shared.md#truck-d15-one-file-for-the-workflow-text-of-all-four-tools): [shared.md](shared.md).

## Minimal runnable example

```python
from sk8r.core.connection import CoreConnection
from sk8r.trucks.opencode import build_opencode_extension

connection = CoreConnection()
assert connection.register(build_opencode_extension())
print(connection.run_command("opencode-info", ()))
```

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `PLUGIN_DIR` | `config.py` | OPENCODE-D1, OPENCODE-D3 |
| `ALT_PLUGIN_DIR` | `config.py` | OPENCODE-D1, OPENCODE-D3 |
| `PLUGIN_PATH` | `config.py` | OPENCODE-D1, OPENCODE-D3 |
| `SKILL_DIR` | `config.py` | OPENCODE-D1, OPENCODE-D3 |
| `SKILL_PATH` | `config.py` | OPENCODE-D1, OPENCODE-D3 |
| `HOOK_COMMAND` | `config.py` | OPENCODE-D2 |
| `HOOK_TIMEOUT_MS` | `config.py` | OPENCODE-D2 |
| `WRITE_TOOLS` | `config.py` | OPENCODE-D3 |
| `SHELL_TOOLS` | `config.py` | OPENCODE-D7 |
| `LEGACY_PLUGIN_HASHES` | `config.py` | OPENCODE-D7 |
| `CONFIG_FILES` | `config.py` | OPENCODE-D2, OPENCODE-D3 |
| `PROTECTED_FILES` | `config.py` | OPENCODE-D3 |
| `PLUGIN_CONTENT` | `config.py` | OPENCODE-D1, OPENCODE-D2, OPENCODE-D7, Q1 |
| `SKILL_CONTENT` | `config.py` | OPENCODE-D1, Q3 |
| `render_plugin` | `plugin_js.py` | OPENCODE-D1, OPENCODE-D2, OPENCODE-D7 |
| `OpenCodeTruck` | `truck.py` | OPENCODE-D1, OPENCODE-D2, OPENCODE-D3, OPENCODE-D7 |
| `OpenCodeTruck.read_event` | `truck.py` | OPENCODE-D3, OPENCODE-D7, Q1 |
| `OpenCodeTruck.edited_files` | `truck.py` | OPENCODE-D3 |
| `OpenCodeTruck.model_names` | `truck.py` | OPENCODE-D3, OPENCODE-D5, Q1 |
| `OpenCodeTruck.command_text` | `truck.py` | OPENCODE-D7 |
| `OpenCodeTruck.command_shells` | `truck.py` | OPENCODE-D7 |
| `OpenCodeTruck.allow` | `truck.py` | OPENCODE-D3 |
| `OpenCodeTruck.deny` | `truck.py` | OPENCODE-D3 |
| `OpenCodeTruck.add_note` | `truck.py` | OPENCODE-D4, OPENCODE-D7 |
| `OpenCodeTruck.find_problem` | `truck.py` | OPENCODE-D2 |
| `find_disabled_plugin` | `doctor.py` | OPENCODE-D2 |
| `main` | `hook.py` | OPENCODE-D2, Q2 |

## Conscious decisions

### OPENCODE-D1: Install a zero-dependency local V2 plugin without editing `opencode.json`

- **Where:** `config.py`, `plugin_js.py`, `truck.py`.
- **Problem:** OpenCode v2 supports both JSON and JSONC (`opencode.json` / `opencode.jsonc`) with comments and trailing commas that a naive JSON rewrite could corrupt, and OpenCode v2.6.7 rejects legacy V1 plugin exports.
- **Chosen design:** OpenCode v2 automatically discovers `.opencode/plugins/*.js` files exporting a default `{ id, setup(ctx) }` object, and natively discovers `.opencode/skills/sk8r/SKILL.md`. Setup writes only those two files in project mode, keeping any user `opencode.json` or `opencode.jsonc` byte-for-byte untouched. Local mode (`--mode local`) writes no project files. `[Tested: test_opencode_setup_and_doctor_verify_plugin_and_policy]`
- **Ruled out:** Rewriting `opencode.json` / `opencode.jsonc` or adding a `package.json` dependency on `@opencode/plugin`.
- **Limits & failure modes:** Contributors using OpenCode v1 (which expects named async function exports rather than default `{ id, setup }`) are not supported; OpenCode v2 is required.

### OPENCODE-D2: Fail closed when the write or command check cannot run

- **Where:** `plugin_js.py` (`render_plugin`), `config.py` (`PLUGIN_CONTENT`), `hook.py` (`main`), `doctor.py` (`find_disabled_plugin`).
- **Problem:** A missing `sk8r-opencode-hook` binary, timeout, crash, or invalid JSON must not let file edits or checked delete/move commands pass silently.
- **Chosen design:** The JS shim looks for `sk8r-opencode-hook` on `PATH` outside the project, by the same rules as [`PROG-D1`](../core/programs.md), and spawns it by its full path asynchronously with `execFile` (15s timeout, 1 MiB buffer, UTF-8 stdin/stdout, slimmed input containing only path/patch/edit-target/command/workdir fields) and throws an `Error` on any spawn error, timeout, non-zero exit, malformed JSON, or missing `"allow"` decision. `main()` exits `2` on unexpected before-tool errors. Doctor reports `broken` when the plugin differs from the template (unless it matches `LEGACY_PLUGIN_HASHES`, OPENCODE-D7), when project `opencode.json`/`opencode.jsonc` disables `-sk8r`/`-*` or another plugin shadows `id: "sk8r"`, when `sk8r-opencode-hook --check` fails, or when the committed policy is not ready. `[Tested: test_opencode_hook_fails_closed_for_writes_and_silent_for_session]` `[Tested: test_opencode_setup_and_doctor_verify_plugin_and_policy]` `[Tested: test_opencode_js_plugin_contract_under_node]` `[Tested: test_opencode_js_shell_and_after_hooks_under_node]` `[Tested: test_opencode_plugin_skips_a_hook_program_from_the_project]`
- **Ruled out:** Failing open with a warning.
- **Limits & failure modes:** Contributors without `sk8r-opencode-hook` on `PATH` outside the project cannot use OpenCode's file-editing tools or run checked shell commands in a repository with this plugin installed.

### OPENCODE-D3: Guard file-editing tools without skipping OpenCode permissions

- **Where:** `truck.py` (`OpenCodeTruck`), and the shared check in `trucks/shared/` ([shared.md](shared.md)).
- **Problem:** OpenCode v2.6.7 exposes `write`, `edit`, and `patch` (all under the `edit` permission umbrella), and other versions or models may use `apply_patch` or `multiedit`.
- **Chosen design:** `ctx.tool.hook("execute.before", ...)` intercepts `WRITE_TOOLS` (case-insensitive) and any tool with `info.options.permission === "edit"`, also when that tool has no name. Passing checks return normally without altering OpenCode's own permission prompts (`allow`/`ask`/`deny`). Denied checks throw `new Error("sk8r: ...")`, which stops the tool before it writes. The hook checks active teammate `model` values or short names (OPENCODE-D5), validates every declared path across `path`/`filePath`/`file_path` and `multiedit` `edits` entries (entries without a path inherit a valid top-level path and fail closed if none is present), rejects ambiguous leading/trailing whitespace, bare `\r`, or BOM in patch targets, checks `sk8r.guard` policy paths, owner-managed `sk8r.toml` and agreement files, and OpenCode guard/config paths at any depth (`.opencode/plugin/`, `.opencode/plugins/`, `.opencode/skills/sk8r/`, `opencode.json`, `opencode.jsonc`), the guard files of the other tools (GUARD-D7 in [guard.md](../guard.md)), and rejects hard-linked or non-regular write targets, symlinks, junctions, relative `..` escapes, and ambiguous Windows names. `[Tested: test_opencode_hook_checks_tools_models_and_protected_paths]` `[Tested: test_opencode_hook_checks_patch_and_multiedit_targets]` `[Tested: test_opencode_hook_denies_links_and_unverifiable_targets]`
- **Ruled out:** Auto-approving through `ctx.permission`.
- **Limits & failure modes:** MCP tools without `permission: "edit"`, direct file writes outside `edit` tools (`generate_image`, `generate_video`, or `Bun.write` under `full_codemode`), global `~/.config/opencode/` config/plugins, and external processes are outside this guard. Under OpenCode's `machines` flag, `cd` can change relative path resolution relative to `ctx.location.directory`. Tools with `permission: "edit"` that do not pass a file path (such as `worktree_remove`) are denied conservatively. POSIX-style `/c/...` or `/mnt/c/...` paths are rejected on native Windows.

### OPENCODE-D4: Inject read-only session context on startup and after compaction

- **Where:** `plugin_js.py` (`render_plugin`), `truck.py` (`OpenCodeTruck.add_note`).
- **Chosen design:** `ctx.session.hook("context", ...)` calls `sk8r-opencode-hook` once per session to fetch the shared bounded Pulse, open-handoff summary, and any uncommitted rule drift from `sk8r.trucks.shared.session_summary.session_summary` and `RuleWatch`, and appends it to `event.system` as reference text. `ctx.session.hook("compaction", ...)` clears the cached summary for that session so the next turn after compaction refreshes it. All context errors fail silently without caching an empty result so sessions are never blocked. `[Tested: test_opencode_hook_fails_closed_for_writes_and_silent_for_session]` `[Tested: test_opencode_js_plugin_contract_under_node]`
- **Ruled out:** Duplicating Pulse/handoff parsing or mutating session storage on startup.
- **Limits & failure modes:** Context injection depends on `event.system` being a mutable array in OpenCode v2's `session.context` hook.

### OPENCODE-D5: A teammate's short name works, but never for another provider

- **Where:** `trucks/shared/writes.py` (`refuse_writes`), `truck.py` (`OpenCodeTruck.model_names`).
- **Problem:** Every other truck accepts the short name from `[teammates.<name>]`. Up to 0.5.0, OpenCode didn't, because it can offer the same model through several providers, and a short name doesn't say which one the owner meant.
- **Decision (2026-12-25):** The short name works like in every truck (Akash: "every truck has same features, and will work the same"). When the tool says which provider it uses, and the owner's `model` names one too (`provider/model`), only that exact pair counts. `[Tested: test_every_truck_accepts_a_teammates_short_name]` `[Tested: test_a_short_name_never_lets_in_another_provider]`
- **Ruled out:** Ignoring short names, or a setting for it in each truck.
- **Limits:** When a model's own name contains a slash, such as `anthropic/some-model` from another provider, write the full `provider/anthropic/some-model`. If OpenCode ever stops naming the provider, the short name counts on its own; 2.6.7 always names it. A `model` without a provider accepts that model from every provider. Write `provider/model` to allow only one.

### OPENCODE-D6: OpenCode doesn't ask about files outside the project

- **Where:** `truck.py` (`stays_in_project = False`), TRUCK-D2 in [shared.md](shared.md).
- **What to know:** sk8r leaves files outside every sk8r project to the AI tool, in every truck. OpenCode's [default policy](https://opencode.ai/docs/permissions) allows them without a question (read 2026-12-25). The guide shows the rule that makes OpenCode ask. sk8r never changes `opencode.json` itself (OPENCODE-D1).

### OPENCODE-D7: Shell command guard via `shell.create.before`, conservative JS fast filter, non-blocking `execute.after`, and legacy upgrade

- **Where:** `config.py` (`SHELL_TOOLS`, `LEGACY_PLUGIN_HASHES`), `plugin_js.py` (`render_plugin`), `truck.py` (`OpenCodeTruck`, `command_text`, `command_shells`, `read_event`).
- **Decision (2026-12-25):**
  - **Prefer OpenCode's reported shell and working folder:** When OpenCode provides `ctx.shell.hook("create.before")` (verified on OpenCode `v2.6.7`), the plugin checks commands there using the exact `event.shell` and `event.cwd` OpenCode passes to the shell process. If a runtime lacks `ctx.shell.hook`, it falls back to `ctx.tool.hook("execute.before")` for `SHELL_TOOLS` (`shell`, `bash`) or any custom tool with `permission === "shell"` (normalized to `"shell"` in `read_event()` so `CommandGuard.is_command()` checks it), using `input.workdir` when present without falling back to another folder if invalid.
  - **Shell language from `event.shell`:** `command_shells()` inspects the basename of `payload["shell"]` (`pwsh`/`powershell` -> `("powershell",)`, `cmd` -> `("cmd",)`, `bash`/`sh`/`zsh`/`dash`/`fish`/`ash`/`ksh`/`mksh` -> `("bash",)`). Only when `shell` is missing or unrecognized does it fall back to `("powershell", "bash")` on Windows (`sys.platform == "win32"`) or `("bash",)` on POSIX.
  - **Conservative JS fast filter:** Before spawning Python, `needsCommandCheck()` skips obviously harmless commands in JavaScript (~0.67 µs per command). Any command longer than 512 characters, containing any non-ASCII or control character, shell syntax (`$`, `` ` ``, `()`, `{}`, `<>`, `@`, `^`, `%`), a `.` source command, `rg --pre`, targeted risky `git` subcommands (`rm`, `mv`, `worktree remove`, `submodule foreach`, `rebase -x`/`--exec`), `gh alias`, or any delete/move/wrapper token (before or after stripping quote/escape/line-continuation obfuscation) is sent to `sk8r-opencode-hook`. Harmless `git` commands (`status`, `diff`, `log`, `commit`, `worktree list`, `submodule status`, `rebase main`) and plain `rg` searches skip Python completely. If the hook cannot run for a checked command, the plugin throws and blocks the command.
  - **Rule-change notices without replacing output:** `ctx.tool.hook("execute.after")` watches `shell` tool completions in the background without mutating `event.result`, and adds each distinct notice to every subsequent model request in that session until the first step after the session goes idle. The `experimental.step` hook (`SessionStep.first` in `@opencode/plugin` 2.6.7 and 2.7.0) detaches the old set only when new work starts, keeping a queued prompt from clearing a notice early, so even a late watch completion writes only to its original set. Compaction waits for the watch before refreshing the summary and preserves the notices. Events without a session ID cannot share notices.
  - **Clean upgrade:** `LEGACY_PLUGIN_HASHES` carries the LF SHA-256 of untouched earlier `sk8r.js` versions (0.5.0 write-only and 0.6.0) so Doctor reports them as `"from an older version"` (`tidy`) instead of `broken`, and setup replaces them cleanly.
  - `[Tested: test_opencode_hook_checks_shell_commands_reported_shell_and_workdir]` `[Tested: test_opencode_rule_watch_and_legacy_plugin_upgrade]` `[Tested: test_opencode_js_filter_never_skips_anything_check_command_refuses]` `[Tested: test_opencode_js_shell_and_after_hooks_under_node]` `[Tested: test_every_truck_matches_on_bash_commands_on_linux]` `[Tested: test_every_truck_matches_on_powershell_commands_on_windows]` `[Tested: test_every_truck_delivers_rule_change_notes_without_replacing_output]`
- **Ruled out:** Starting Python on every harmless command (~336 ms each), guessing the shell when `shell.create.before` already names it, or mutating `event.result` in `execute.after`.
- **Limits & failure modes:** Because `execute.after` has no direct feedback channel into the tool result without mutating it, rule-change notes arrive on the next `session.context` turn. Hook registration in OpenCode `v2.6.7` was verified with `opencode debug agents --standalone`; full live shell tool execution in an AI chat still needs a live run. When `ctx.shell.hook("create.before")` is available, the plugin does not separately intercept custom tools with `permission === "shell"`: a custom tool that runs through OpenCode's shell should still hit `shell.create.before`, while one that spawns a process directly would not be checked.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `PLUGIN_CONTENT`, `OpenCodeTruck.model_names` | Active model is cached during `session.context` and forwarded to `tool.execute.before` | OpenCode v2.6.7 provides `event.model` (`{ providerID, id, variant }`) in `session.context`, not directly on `tool.execute.before` |
| Q2 | `main` | Reads stdin as raw UTF-8 bytes | Prevents Windows code-page corruption of non-ASCII file paths |
| Q3 | `SKILL_CONTENT`, `PLUGIN_CONTENT` | CRLF and LF copies both count as current | Git on Windows may check out committed `.js` and `.md` files with CRLF line endings |

## Guard explanations

An explicit denial becomes an Error with the sanitized reason, including legacy text, stripped of 7-bit/C1 ANSI,
control, and bidi/zero-width characters (including `U+061C`) and bounded to 600 Unicode code points without splitting
surrogate pairs. A blank, non-string, or control-only reason falls back to `guard.denied`.
Launch failure, timeout and nonzero exit produce `guard.unavailable`. Malformed JSON and missing or unknown decisions produce `guard.invalid_reply`.
Only `allow` passes. The previous generated plugin is recognized as outdated. Refresh it through project setup.
[Tested: test_opencode_distinguishes_process_errors_and_bad_replies] [Tested: test_opencode_js_plugin_contract_under_node]

See the [shared identifier contract](shared.md#truck-d14-explain-a-refusal-inside-the-clients-reason-field).
