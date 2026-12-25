# Antigravity Truck (`sk8r.trucks.antigravity`)

## Summary

`sk8r.trucks.antigravity` is the Google Antigravity client truck built on `CoreConnection` (`sk8r.extensions` entry point `antigravity`). It installs a self-contained native Antigravity plugin under `.agents/plugins/sk8r/` and exposes a fast, local-only hook console script (`sk8r-antigravity-hook`, backed by `sk8r.trucks.antigravity.hook:main`) that connects Antigravity's `PreToolUse` and `SessionStart` lifecycle events to `sk8r.guard`, `sk8r.core.records`, and `sk8r.handoff`.

**Compliance boundary:** Official documented Antigravity plugin, hook, and skill surfaces only (per Antigravity's documented plugin and lifecycle hooks schemas: top-level named hook entry in root `hooks.json`, grouped `PreToolUse` with `matcher` + `hooks`, flat `SessionStart` handler list, camelCase protojson payloads, and `injectSteps[].systemMessage.systemMessage`). Local-only, zero runtime dependencies, zero credential access, and zero quota or limit workarounds. `sk8r.core` remains strictly acyclic and unaware of `sk8r.trucks`.

**Layout:** Package (`trucks/antigravity/`) split into plugin asset templates (`assets.py`), the lifecycle hook runner (`hook.py`), payload reading (`hook_paths.py`), setup planning and Doctor health checks (`setup_and_checks.py`), extension registration (`extension.py`), and curated re-exports (`__init__.py`).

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
| `PLUGIN_NAME` | `assets.py` | ANTIGRAVITY-D1 |
| `PLUGIN_REL_DIR` | `assets.py` | ANTIGRAVITY-D1 |
| `PLUGIN_MANIFEST_REL` | `assets.py` | ANTIGRAVITY-D1 |
| `PLUGIN_HOOKS_REL` | `assets.py` | ANTIGRAVITY-D1, Q1 |
| `PLUGIN_SKILL_REL` | `assets.py` | ANTIGRAVITY-D1 |
| `HOOK_COMMAND` | `assets.py` | ANTIGRAVITY-D4 |
| `WRITE_TOOL_MATCHER` | `assets.py` | ANTIGRAVITY-D3 |
| `HOOK_TIMEOUT_SECONDS` | `assets.py` | ANTIGRAVITY-D4 |
| `SKILL_MARKDOWN` | `assets.py` | ANTIGRAVITY-D1 |
| `render_plugin_manifest` | `assets.py` | ANTIGRAVITY-D1 |
| `render_hooks_config` | `assets.py` | ANTIGRAVITY-D1, ANTIGRAVITY-D3, ANTIGRAVITY-D4, Q1 |
| `render_skill_markdown` | `assets.py` | ANTIGRAVITY-D1 |
| `expected_plugin_files` | `assets.py` | ANTIGRAVITY-D1 |
| `resolve_hook_project_root` | `hook_paths.py` | ANTIGRAVITY-D4 |
| `find_hook_cwd` | `hook_paths.py` | ANTIGRAVITY-D4 |
| `extract_target_paths` | `hook_paths.py` | ANTIGRAVITY-D2, ANTIGRAVITY-D3 |
| `handle_pre_tool_use` | `hook.py` | ANTIGRAVITY-D2, ANTIGRAVITY-D3, Q2 |
| `handle_session_start` | `hook.py` | ANTIGRAVITY-D3, Q3 |
| `dispatch_hook_payload` | `hook.py` | ANTIGRAVITY-D3, ANTIGRAVITY-D4 |
| `main` | `hook.py` | ANTIGRAVITY-D4, Q2 |
| `plan_antigravity_setup` | `setup_and_checks.py` | ANTIGRAVITY-D1 |
| `check_antigravity_plugin` | `setup_and_checks.py` | ANTIGRAVITY-D1 |
| `antigravity_info_command` | `setup_and_checks.py` | ANTIGRAVITY-D1 |
| `ANTIGRAVITY_GUIDE_CONTENT` | `extension.py` | ANTIGRAVITY-D1 |
| `build_antigravity_extension` | `extension.py` | ANTIGRAVITY-D1 |

## Conscious decisions (Akash's design log for Bucket 2)

### ANTIGRAVITY-D1: In-repo truck under `src/sk8r/trucks/antigravity/` installing a native `.agents/plugins/sk8r/` plugin

- **Where:** `assets.py`, `setup_and_checks.py`, `extension.py`, `pyproject.toml`.
- **Decision (2026-12-23):** Ship Bucket 2 client trucks in-repo under `src/sk8r/trucks/<client>/` registered via `[project.entry-points."sk8r.extensions"]`, and install Antigravity files into a self-contained native plugin directory `.agents/plugins/sk8r/` (`plugin.json`, root `hooks.json`, `skills/sk8r/SKILL.md`).
- **Why:**
  - Keeps `2.0-rc` packaging simple (zero extra repos/packages or third-party deps) while `test_core_does_not_import_sibling_application_packages` enforces that `sk8r.core` never imports `sk8r.trucks`.
  - `.agents/plugins/sk8r/` is non-destructive: it never overwrites a user's root `.agents/hooks.json` or `AGENTS.md`, and users can disable or re-enable it via `agy plugin disable sk8r` or `config.json` without losing their preference on reinstall.
  - `plan_antigravity_setup()` skips plugin writes when `ctx.mode == "local"` so local-only setups never write tracked files into the repository.
  - `check_antigravity_plugin()` validates symlink/reparse safety (using `inspect_link_state()` and `assert_no_links_within()`) and compares installed files byte-for-byte against `expected_plugin_files()`, catching disabled hooks or replaced commands. `[Intent]` `[Tested: test_antigravity_setup_installs_native_plugin_and_doctor_verifies]`
- **Ruled out:** Separate `sk8r-antigravity` package before `2.0-rc`, mutating root `.agents/hooks.json`, or loose structural Doctor checks that miss disabled/replaced hooks.
- **Limits & failure modes:** If a truck later needs an independent release cadence or third-party dependencies, it can be extracted to a standalone package keeping the exact same `sk8r.extensions` entry-point name `antigravity`.

### ANTIGRAVITY-D2: `PreToolUse` hard-denies protected/forbidden/unverified paths and asks on `modelName: "auto"`

- **Where:** `hook.py`, `hook_paths.py` (`handle_pre_tool_use`, `extract_target_paths`), and the shared check in `trucks/shared/` ([shared.md](shared.md)).
- **Decision (2026-12-23):**
  - Always hard-`deny` missing/ambiguous write targets, conflicting multi-key path arguments, missing/`null`/empty/non-string `modelName`, relative targets when `cwd` is outside the project root, symlink/junction components or escapes outside the project root, writes inside `.agents/plugins/sk8r/` (preventing self-disabling), the guard files of the other tools (GUARD-D7 in [guard.md](../guard.md)), protected files (`sk8r.toml`, `AGENTS.md`), files with hard links (TRUCK-D3), `never_create` patterns, and missing/tampered policies.
  - When Antigravity explicitly reports `modelName: "auto"` on a clean, verified path, return `decision: "ask"` so Antigravity prompts the user instead of silently allowing or hard-blocking auto-routed sessions.
  - Concrete model names are checked against `[teammates]` and hard-denied if unlisted.
- **Why:** Antigravity's hook stdin sends `modelName: "auto"` whenever auto-routing is enabled. Hard-denying every auto-routed write would break normal workflows, while allowing unverified targets or self-modification would weaken the agreement boundary. `[Intent]` `[Tested: test_antigravity_pre_tool_use_auto_model_asks_on_normal_and_denies_protected]` `[Tested: test_antigravity_pre_tool_use_enforces_listed_unlisted_and_forbidden_paths]` `[Tested: test_antigravity_pre_tool_use_denies_unknown_ambiguous_symlink_and_self_writes]` `[Tested: test_antigravity_denies_hard_links_to_protected_files]`
- **Ruled out:** Blindly allowing `modelName: "auto"`, allowing matched write tools with unrecognized path keys, or leaving `.agents/plugins/sk8r/` writable by agents.
- **Limits & failure modes:** Per Antigravity's hook contract, `decision: "ask"` respects Antigravity's cached "Always Allow" permissions (it is not an unconditional `force_ask`). Concrete `modelName` values must match `[teammates]` keys or `model` values exactly; if Antigravity emits an unmapped display name, the hook fails closed (`deny`).

### ANTIGRAVITY-D3: v1 hooks cover `PreToolUse` (write/edit tools) and lightweight read-only `SessionStart`

- **Where:** `assets.py` (`WRITE_TOOL_MATCHER`, `render_hooks_config`), `hook.py` (`handle_pre_tool_use`, `handle_session_start`, `dispatch_hook_payload`).
- **Decision (2026-12-23):** Register both `PreToolUse` (matched to file-write/edit tools) and `SessionStart` (injects a compact, length-capped `systemMessage` with current `TODO.md` Pulse and open handoff count when present).
- **Why:** `PreToolUse` enforces `sk8r.guard` before edits, and `SessionStart` fires once per session to surface active Pulse and open handoffs without polling or mutating `state_dir`. `[Intent]` `[Tested: test_antigravity_session_start_injects_readonly_pulse_and_handoff_summary]`
- **Ruled out:** `PreInvocation` (fires on every model call in a turn, adding latency and repeat-injection risk) and `PostToolUse`/`Stop` for v1.
- **Limits & failure modes:** `WRITE_TOOL_MATCHER` covers file-write/edit tools only; it does not intercept shell commands (`run_command`) or delete/move/rename tools. `SessionStart` reads at most 256 KiB of `TODO.md` directly via `parse_pulse_block()` and `open_handoff_service().count_open()` so it never writes `pulse_notices.json` or any lockfile.

### ANTIGRAVITY-D4: Dedicated console script hook command (`sk8r-antigravity-hook`)

- **Where:** `assets.py` (`HOOK_COMMAND`), `hook.py` (`main`), `hook_paths.py` (`resolve_hook_project_root`, `find_hook_cwd`), `pyproject.toml`.
- **Decision (2026-12-23):** Ship a dedicated minimal console script `sk8r-antigravity-hook = "sk8r.trucks.antigravity.hook:main"` and invoke `sk8r-antigravity-hook` directly from `hooks.json` rather than routing every tool call through `sk8r --ext antigravity ext run ...` or relying on global `python` on `PATH`.
- **Why:** `PreToolUse` runs synchronously on the critical path of every file edit. A dedicated console script avoids full CLI parsing and `importlib.metadata` entry-point scanning on every edit, works cleanly under isolated tool installs (`uv tool install sk8r`, `pipx install sk8r`), `python3`-only POSIX systems, and Windows without colliding with the Windows Store `python` alias, and does not prepend the repository or `.agents/plugins/sk8r/` CWD to `sys.path`. `sk8r.trucks.antigravity.__init__` also avoids eagerly importing `hook` so `python -P -m sk8r.trucks.antigravity.hook` still runs without a `runpy` warning. `[Intent]` `[Tested: test_antigravity_hook_cli_main_roundtrip_and_fail_closed_errors]`
- **Ruled out:** `sk8r --ext antigravity ext run antigravity-hook` on every tool call, bare `python -m` (which breaks under `uv tool`/`pipx`/`python3`-only systems), or OS-specific wrapper scripts.
- **Limits & failure modes:** Because Antigravity user/workspace hooks fail open when a hook process cannot launch or exits non-zero, `sk8r-antigravity-hook` must be on Antigravity's `PATH`. Doctor looks for `sk8r-antigravity-hook` on `PATH` outside the project ([`PROG-D1`](../core/programs.md)), probes `sk8r-antigravity-hook --check`, and reports `broken` if the executable is missing or fails. `main()` reads stdin as bytes, because Windows would decode text with the system code page and corrupt non-ASCII paths. `[Tested: test_every_truck_gives_the_same_basic_answers]` Malformed JSON, unknown event names and unexpected exceptions are caught and converted into exit-`0` `{"decision": "deny", "reason": "..."}` responses for `PreToolUse` / unparseable inputs.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `PLUGIN_HOOKS_REL` | `hooks.json` lives at `.agents/plugins/sk8r/hooks.json`, never `hooks/hooks.json` | Antigravity's runtime plugin loader only stages `hooks/hooks.json` for imported Gemini/Claude extensions; native plugins containing `plugin.json` must place `hooks.json` at the plugin root |
| Q2 | `main` | Always exits `0`, catches all errors, and emits strict camelCase protojson on `stdout` | Antigravity user/workspace `PreToolUse` hooks fail open on non-zero exit codes or malformed JSON; denials and errors must exit `0` with `{"decision": "deny", "reason": "..."}` |
| Q3 | `handle_session_start` | Uses the shared truck summary in `_session_context.py`, which reads Pulse with bounded `parse_pulse_block()` | `RecordsStore.read_pulse()` may persist `pulse_notices.json` in `state_dir`. `SessionStart` stays read-only. |
