# Antigravity Truck (`sk8r.trucks.antigravity`)

## Summary

`sk8r.trucks.antigravity` is the Google Antigravity client truck built on `CoreConnection` (`sk8r.extensions` entry point `antigravity`). It installs a self-contained native Antigravity plugin under `.agents/plugins/sk8r/` and exposes a fast, local-only hook console script (`sk8r-antigravity-hook`, backed by `sk8r.trucks.antigravity.hook:main`) that connects Antigravity's `PreToolUse`, `PostInvocation`, and `SessionStart` lifecycle events to `sk8r.guard`, `sk8r.core.records`, and `sk8r.handoff`.

**Compliance boundary:** Official documented Antigravity plugin, hook, and skill surfaces only (per Antigravity's documented plugin and lifecycle hooks schemas in `~/.gemini/antigravity-cli/builtin/skills/agy-customizations/docs/hooks.md`: top-level named hook entry in root `hooks.json`, grouped `PreToolUse` with `matcher` + `hooks`, flat `PostInvocation` and `SessionStart` handler lists, camelCase protojson payloads, and `injectSteps[].systemMessage.systemMessage`). Local-only, zero runtime dependencies, zero credential access, and zero quota or limit workarounds. `sk8r.core` remains strictly acyclic and unaware of `sk8r.trucks`.

**Layout:** Package (`trucks/antigravity/`) split into `truck.py` (`AntigravityTruck`, everything that differs from other tools), `config.py` (plugin files), `payload.py` (reading the input) and `hook.py` (starts the hook program). The rest is shared by all trucks, also [the skill's text](shared.md#truck-d15-one-file-for-the-workflow-text-of-all-four-tools): [shared.md](shared.md).

## Minimal runnable example

```python
from sk8r.core.connection import CoreConnection
from sk8r.trucks.antigravity import build_antigravity_extension

connection = CoreConnection()
assert connection.register(build_antigravity_extension())
print(connection.run_command("antigravity-info", ()))
```

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `PLUGIN_VERSION` | `config.py` | AGY-D1 |
| `LEGACY_MANIFEST_HASHES` | `config.py` | AGY-D1 |
| `PLUGIN_NAME` | `config.py` | AGY-D1 |
| `PLUGIN_REL_DIR` | `config.py` | AGY-D1 |
| `PLUGIN_MANIFEST_REL` | `config.py` | AGY-D1 |
| `PLUGIN_HOOKS_REL` | `config.py` | AGY-D1, AGY-D8, Q1 |
| `PLUGIN_SKILL_REL` | `config.py` | AGY-D1 |
| `HOOK_COMMAND` | `config.py` | AGY-D4 |
| `WRITE_TOOL_MATCHER` | `config.py` | AGY-D3 |
| `SHELL_TOOL_MATCHER` | `config.py` | AGY-D8 |
| `LEGACY_HOOKS_HASHES` | `config.py` | AGY-D8 |
| `OLD_HOOK_COMMAND` | `config.py` | AGY-D8 |
| `HOOK_TIMEOUT_SECONDS` | `config.py` | AGY-D4 |
| `SKILL_MARKDOWN` | `config.py` | AGY-D1 |
| `render_plugin_manifest` | `config.py` | AGY-D1 |
| `render_hooks_config` | `config.py` | AGY-D1, AGY-D3, AGY-D4, AGY-D8, Q1 |
| `find_hook_folder` | `payload.py` | AGY-D4, AGY-D7 |
| `find_hook_cwd` | `payload.py` | AGY-D4, AGY-D6 |
| `find_command_cwd` | `payload.py` | AGY-D6, AGY-D8 |
| `extract_target_paths` | `payload.py` | AGY-D2, AGY-D3 |
| `extract_command_line` | `payload.py` | AGY-D8 |
| `AntigravityTruck` | `truck.py` | AGY-D1, AGY-D2, AGY-D3, AGY-D7, AGY-D8 |
| `AntigravityTruck.read_event` | `truck.py` | AGY-D3, AGY-D4, AGY-D6, AGY-D8 |
| `AntigravityTruck.installed_hook_command` | `truck.py` | AGY-D8 |
| `AntigravityTruck.session_root` | `truck.py` | AGY-D4 |
| `AntigravityTruck.edited_files` | `truck.py` | AGY-D2 |
| `AntigravityTruck.model_names` | `truck.py` | AGY-D2 |
| `AntigravityTruck.is_auto_model` | `truck.py` | AGY-D2 |
| `AntigravityTruck.command_text` | `truck.py` | AGY-D8 |
| `AntigravityTruck.command_shell` | `truck.py` | AGY-D8 |
| `AntigravityTruck.allow` | `truck.py` | AGY-D2 |
| `AntigravityTruck.deny` | `truck.py` | AGY-D2 |
| `AntigravityTruck.ask` | `truck.py` | AGY-D2 |
| `AntigravityTruck.failed` | `truck.py` | AGY-D4, AGY-D5, Q2 |
| `AntigravityTruck.add_note` | `truck.py` | AGY-D3, AGY-D8, Q3 |
| `main` | `hook.py` | AGY-D4, Q2 |

## Conscious decisions (Akash's design log for Bucket 2)

### AGY-D1: In-repo truck under `src/sk8r/trucks/antigravity/` installing a native `.agents/plugins/sk8r/` plugin

- **Where:** `config.py`, `truck.py`, `pyproject.toml`.
- **Decision (2026-12-23):** Ship Bucket 2 client trucks in-repo under `src/sk8r/trucks/<client>/` registered via `[project.entry-points."sk8r.extensions"]`, and install Antigravity files into a self-contained native plugin directory `.agents/plugins/sk8r/` (`plugin.json`, root `hooks.json`, `skills/sk8r/SKILL.md`).
- **Plugin version (30 December 2026).** Antigravity strict validation requires a version for marketplace discovery. Version the installed plugin independently of the Python package so unrelated package updates do not invalidate a working manifest. When changing the plugin version, add the previous manifest's normalized SHA-256 to `LEGACY_MANIFEST_HASHES`. Doctor recognizes the original versionless manifest as outdated and flags other edits for review. [Tested: test_antigravity_manifest_upgrade_distinguishes_local_edits]
- **Why:**
  - Keeps `2.0-rc` packaging simple (zero extra repos/packages or third-party deps) while `test_core_does_not_import_sibling_application_packages` enforces that `sk8r.core` never imports `sk8r.trucks`.
  - `.agents/plugins/sk8r/` is non-destructive: it never overwrites a user's root `.agents/hooks.json` or `AGENTS.md`, and users can disable or re-enable it via `agy plugin disable sk8r` or `config.json` without losing their preference on reinstall.
  - Setup skips the plugin files in local mode so local-only setups never write tracked files into the repository.
  - Doctor refuses links and compares the installed files with the ones sk8r writes, catching disabled hooks or replaced commands. Windows line endings count as the same, because Git can check the files out that way. `[Intent]` `[Tested: test_antigravity_setup_installs_native_plugin_and_doctor_verifies]`
- **Ruled out:** Separate `sk8r-antigravity` package before `2.0-rc`, mutating root `.agents/hooks.json`, or loose structural Doctor checks that miss disabled/replaced hooks.
- **Limits & failure modes:** If a truck later needs an independent release cadence or third-party dependencies, it can be extracted to a standalone package keeping the exact same `sk8r.extensions` entry-point name `antigravity`.

### AGY-D2: `PreToolUse` hard-denies protected/forbidden/unverified paths and asks on `modelName: "auto"`

- **Where:** `truck.py`, `payload.py` (`extract_target_paths`), and the shared check in `trucks/shared/` ([shared.md](shared.md)).
- **Decision (2026-12-23):**
  - Always hard-`deny` missing/ambiguous write targets, conflicting multi-key path arguments, missing/`null`/empty/non-string `modelName`, relative targets without a usable `cwd` (AGY-D6), symlink/junction components and escapes from the project through links, writes inside `.agents/plugins/sk8r/` (preventing self-disabling), the guard files of the other tools (GUARD-D7 in [guard.md](../guard.md)), protected files (`sk8r.toml`, `AGENTS.md`), files with hard links (TRUCK-D3), `never_create` patterns, and missing/tampered policies.
  - When Antigravity explicitly reports `modelName: "auto"` on a clean, verified path, return `decision: "ask"` so Antigravity prompts the user instead of silently allowing or hard-blocking auto-routed sessions.
  - Concrete model names are checked against `[teammates]` and hard-denied if unlisted.
- **Why:** Antigravity's hook stdin sends `modelName: "auto"` whenever auto-routing is enabled. Hard-denying every auto-routed write would break normal workflows, while allowing unverified targets or self-modification would weaken the agreement boundary. `[Intent]` `[Tested: test_antigravity_pre_tool_use_auto_model_asks_on_normal_and_denies_protected]` `[Tested: test_antigravity_pre_tool_use_enforces_listed_unlisted_and_forbidden_paths]` `[Tested: test_antigravity_pre_tool_use_denies_unknown_ambiguous_symlink_and_self_writes]` `[Tested: test_antigravity_denies_hard_links_to_protected_files]`
- **Ruled out:** Blindly allowing `modelName: "auto"`, allowing matched write tools with unrecognized path keys, or leaving `.agents/plugins/sk8r/` writable by agents.
- **Limits & failure modes:** Per Antigravity's hook contract, `decision: "ask"` respects Antigravity's cached "Always Allow" permissions (it is not an unconditional `force_ask`). Concrete `modelName` values must match `[teammates]` keys or `model` values exactly; if Antigravity emits an unmapped display name, the hook fails closed (`deny`).

### AGY-D3: Hooks cover `PreToolUse` (write/edit and `run_command`), `PostInvocation`, and `SessionStart`

- **Where:** `config.py` (`WRITE_TOOL_MATCHER`, `SHELL_TOOL_MATCHER`, `render_hooks_config`), `truck.py` (`AntigravityTruck`).
- **Decision (2026-12-23, extended 2026-12-25):** Register `PreToolUse` (two groups: file-write/edit tools and `run_command`), `PostInvocation` (flat handler list for rule-change notices, AGY-D8), and `SessionStart` (injects a compact, length-capped `systemMessage` with current `TODO.md` Pulse, open handoff count, and any uncommitted rule drift while recording the rule-watch baseline).
- **Why:** `PreToolUse` enforces `sk8r.guard` before edits and destructive commands, `SessionStart` fires once per session without writing `pulse_notices.json` or lockfiles, and `PostInvocation` delivers rule-change notes after commands without overwriting tool output. `[Intent]` `[Tested: test_antigravity_session_start_injects_readonly_pulse_and_handoff_summary]`
- **Ruled out:** `PreInvocation` (fires on every model call in a turn, adding latency and repeat-injection risk) and `PostToolUse` (only supports `overwriteResult`, which replaces the command's output).
- **Limits & failure modes:** `SessionStart` reads at most 256 KiB of `TODO.md` directly via `parse_pulse_block()` and `open_handoff_service().count_open()` so it never writes `pulse_notices.json` or any lockfile; `RuleWatch` only persists `guard-watch.json` in `resolve_state_dir()`.

### AGY-D4: Dedicated console script hook command (`sk8r-antigravity-hook`)

- **Where:** `config.py` (`HOOK_COMMAND`), `hook.py` (`main`), `payload.py` (`find_hook_folder`, `find_hook_cwd`), `pyproject.toml`.
- **Decision (2026-12-23):** Ship a dedicated minimal console script `sk8r-antigravity-hook = "sk8r.trucks.antigravity.hook:main"` and invoke `sk8r-antigravity-hook` directly from `hooks.json` rather than routing every tool call through `sk8r --ext antigravity ext run ...` or relying on global `python` on `PATH`.
- **Why:** `PreToolUse` runs synchronously on the critical path of every file edit and `run_command`. A dedicated console script avoids full CLI parsing and `importlib.metadata` entry-point scanning on every edit, works cleanly under isolated tool installs (`uv tool install sk8r`, `pipx install sk8r`), `python3`-only POSIX systems, and Windows without colliding with the Windows Store `python` alias, and does not prepend the repository or `.agents/plugins/sk8r/` CWD to `sys.path`. `sk8r.trucks.antigravity.__init__` also avoids eagerly importing `hook` so `python -P -m sk8r.trucks.antigravity.hook` still runs without a `runpy` warning. `[Intent]` `[Tested: test_antigravity_hook_cli_main_roundtrip_and_fail_closed_errors]`
- **Ruled out:** `sk8r --ext antigravity ext run antigravity-hook` on every tool call, bare `python -m` (which breaks under `uv tool`/`pipx`/`python3`-only systems), or OS-specific wrapper scripts.
- **Limits & failure modes:** Because Antigravity user/workspace hooks fail open when a hook process cannot launch or exits non-zero, `sk8r-antigravity-hook` must be on Antigravity's `PATH`. Doctor looks for `sk8r-antigravity-hook` on `PATH` outside the project ([`PROG-D1`](../core/programs.md)), probes `sk8r-antigravity-hook --check`, and reports `broken` if the executable is missing or fails. `main()` reads stdin as bytes, because Windows would decode text with the system code page and corrupt non-ASCII paths. `[Tested: test_every_truck_gives_the_same_basic_answers]` Malformed JSON, unknown event names and unexpected exceptions are caught and converted into exit-`0` `{"decision": "deny", "reason": "..."}` responses for `PreToolUse` / unparseable inputs.

### AGY-D5: Say no in words, because Antigravity takes an error as a yes

- **Where:** `truck.py` (`AntigravityTruck.failed`), `trucks/shared/base.py` (TRUCK-D10 in [shared.md](shared.md)).
- **Decision (Akash, 2026-12-25):** sk8r answers its own errors with a clear denial, not with an error code. If the first way to deny breaks, it uses the truck's ordinary denial. `[Tested: test_the_last_resort_still_blocks]`
- **Who decides what:** sk8r decides while it can answer. When the hook can't start or can't answer at all, Antigravity decides, and it lets the edit or command through. sk8r can't change that. So Doctor starts the hook program, and setup asks the person to run Doctor after every change.
- **Ruled out:** Exit code 2, which blocks in the other tools.

### AGY-D6: Never guess which folder a relative path belongs to

- **Where:** `truck.py` (`AntigravityTruck.read_event`), `payload.py` (`find_hook_cwd`, `find_command_cwd`).
- **Problem:** When the working folder was missing, empty or no longer there, sk8r used the first open workspace instead. With two projects open, a relative path could then be checked against the wrong project's rules.
- **Decision (2026-12-25):** A relative path needs the working folder that Antigravity reports. Without one, sk8r refuses the edit and says that the path isn't absolute, so the AI can try again with the full path. This also holds when only one workspace is open, because the folder could be anywhere inside it. Full paths work as before: the project that owns the file decides. For `run_command`, `find_command_cwd()` uses `toolCall.args.Cwd` when given; when `Cwd` is left out, it uses the payload's `cwd`, and only when `Cwd` is given and unusable (empty, relative, or missing on disk) does it refuse delete/move commands without falling back to payload `cwd`. `[Tested: test_antigravity_never_guesses_the_folder_of_a_relative_path]` `[Tested: test_antigravity_checks_run_command_with_cwd_and_os_shell]`
- **Why it costs nothing:** Antigravity's docs say `cwd` is empty when a conversation has no workspace, and don't say whether paths can be relative. In 166 real chats on one PC (1.6.4 and older), all 1,479 file edits used a full path.
- **Ruled out:** Guessing only when one workspace is open, or trying each workspace in turn.

### AGY-D7: Outside the project, Antigravity works like the other trucks

- **Where:** `truck.py` (`stays_in_project = False`), TRUCK-D2 in [shared.md](shared.md).
- **Problem:** Up to 0.5.0, sk8r refused every edit outside the session's project, also in a second project that was open in Antigravity.
- **Decision (Akash, 2026-12-25):** "They might do things differently under the hood but every truck has same features, and will work the same". A file in another sk8r project follows that project's agreement. Other files outside are left to Antigravity's own permissions. The project is found like in the other trucks: the Git repository around the working folder, also when only a subfolder is open. A path with a space at the end is refused on Windows, like everywhere else. `[Tested: test_a_chat_in_a_subfolder_still_belongs_to_the_whole_project]` `[Tested: test_outside_the_project_its_own_rules_or_the_tool_decide]`
- **Why `allow` is safe here:** Antigravity's docs (read 2026-12-25) say that `"allow"` goes on to its "normal permission checks", and that files outside the workspace ask by default. The Auto and Turbo presets ask less. The docs bundled with 1.6.4 say only "Automatically allow the tool execution". Not tried in a live session.
- **Ruled out:** Treating the open workspace as the project. In a subfolder, links elsewhere in the project then went unchecked.
- **Limits:** When the arguments name one file inside and another outside a project, the edit is refused.

### AGY-D8: Command checks on `run_command`, OS-based shell selection, `PostInvocation` rule watch, and legacy upgrade

- **Where:** `config.py` (`SHELL_TOOL_MATCHER`, `LEGACY_HOOKS_HASHES`, `render_hooks_config`), `payload.py` (`find_command_cwd`, `extract_command_line`), `truck.py` (`AntigravityTruck.command_text`, `AntigravityTruck.command_shell`, `AntigravityTruck.add_note`).
- **Decision (2026-12-25):**
  - `AntigravityTruck` inherits from `StandardTruck`, adding `PreToolUse` on `run_command` (reading `toolCall.args.CommandLine` and optional `toolCall.args.Cwd`) and `PostInvocation` (flat handler list) for `RuleWatch`.
  - **Shell language per OS:** `command_shell()` returns `"powershell"` on Windows (`sys.platform == "win32"`) and `"bash"` on Linux and macOS. Antigravity's runtime tool spec and 1,900 observed Windows calls use `pwsh` on Windows, while Linux and macOS run the user's POSIX shell (`bash`/`zsh`). Using the OS shell avoids false positives from parsing PowerShell syntax as Bash.
  - **Rule-change notices via `PostInvocation`:** Per bundled Antigravity hook docs (`~/.gemini/antigravity-cli/builtin/skills/agy-customizations/docs/hooks.md`), `PostToolUse` only supports `overwriteResult` (which would replace the command's output), whereas `PostInvocation` accepts `injectSteps: [{"systemMessage": {"systemMessage": note}}]` without touching tool output.
  - **Clean upgrade from write-only plugins:** `LEGACY_HOOKS_HASHES` carries the LF SHA-256 of the pre-command-guard `hooks.json` so Doctor reports untouched earlier installs as `"from an older version"` (`tidy`) instead of `broken`, and setup updates them cleanly.
  - **The old name keeps working:** plugins from 0.4.0 to 0.5.0 start `sk8r-agy-hook`. 0.6.0 removed that name, so Antigravity edited without a guard until setup ran again. The name is back and starts the same hook. Those plugins check file edits; delete and move commands are checked after setup. Doctor tests the program that the installed plugin starts (`installed_hook_command`), so a missing old name counts as broken. `[Tested: test_the_old_hook_name_still_starts_the_guard]`
  - `[Tested: test_antigravity_checks_run_command_with_cwd_and_os_shell]` `[Tested: test_antigravity_post_invocation_notices_rule_changes_without_overwrite]` `[Tested: test_antigravity_legacy_hooks_report_outdated_and_upgrade_cleanly]` `[Tested: test_every_truck_matches_on_bash_commands_on_linux]` `[Tested: test_every_truck_matches_on_powershell_commands_on_windows]` `[Tested: test_every_truck_delivers_rule_change_notes_without_replacing_output]`
- **Ruled out:** `PostToolUse` with `overwriteResult`, or running dual-shell parsing on Windows when Antigravity runs PowerShell.
- **Limits & failure modes:** Antigravity `PreToolUse` supports tool-name matchers only (no argument filter), so every `run_command` pays one hook start (~324 ms median on Windows). `PostInvocation` has no matcher and fires once per model turn (~331 ms median on Windows). When `sk8r-antigravity-hook` cannot start, Antigravity lets both file edits and delete/move commands through.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `PLUGIN_HOOKS_REL` | `hooks.json` lives at `.agents/plugins/sk8r/hooks.json`, never `hooks/hooks.json` | Antigravity's runtime plugin loader only stages `hooks/hooks.json` for imported Gemini/Claude extensions; native plugins containing `plugin.json` must place `hooks.json` at the plugin root |
| Q2 | `AntigravityTruck.failed`, `main` | Always exits `0`, catches all errors, and emits strict camelCase protojson on `stdout` | Antigravity user/workspace `PreToolUse` hooks fail open on non-zero exit codes or malformed JSON; denials and errors must exit `0` with `{"decision": "deny", "reason": "..."}` |
| Q3 | `AntigravityTruck.add_note` | Uses the shared truck summary in `shared/session_summary.py`, which reads Pulse with bounded `parse_pulse_block()` | `RecordsStore.read_pulse()` may persist `pulse_notices.json` in `state_dir`. `SessionStart` stays read-only. |

## Guard explanations

A denial or handled check failure returns only `decision` and `reason` on stdout and exits 0. Auto-model questions remain unchanged. A missing executable can still let a call through.

See the [shared identifier contract](shared.md#truck-d14-explain-a-refusal-inside-the-clients-reason-field).
