# Core Settings (`sk8r.core.settings`)

## Summary

`sk8r.core.settings` defines typed setting schemas, loads and validates TOML configuration across three layers (`default` -> `user` -> `project`) with provenance tracking, enforces one-way safety monotonicity, and provides zero-dependency TOML emission and comment-preserving in-place patching.

Project configuration (`sk8r.toml`) is treated as potentially untrusted: it may override non-safety settings or tighten safety guards, but it can never loosen a user's safety baseline or override `[messages]` wording.

**Layout:** Package (`settings/`) split into two halves — schema & layered store (`models.py`, `defaults.py`, `validate.py`, `store.py`) and zero-dependency TOML tooling under `toml/` (`toml/render.py`, `toml/scan.py`, `toml/layout.py`, `toml/patch.py`).

## Minimal runnable example

Run with `sk8r` installed (or `src` on `PYTHONPATH`); uses a temporary folder only:

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.core.settings import SettingsStore

with TemporaryDirectory() as folder:
    personal = Path(folder) / "defaults.toml"
    project = Path(folder) / "sk8r.toml"
    personal.write_text('[project]\nkind = "general"\n', encoding="utf-8")
    project.write_text('[project]\nname = "day-trip"\n', encoding="utf-8")
    values = SettingsStore().load(
        user_defaults_path=personal, project_config_path=project
    )
    assert values.get("project", "name") == "day-trip"
    assert values.get("project", "kind") == "general"
    for key in ("name", "kind", "plan"):
        print(key, values.source_of("project", key))
```

## Reading order & file guide

Read the eight implementation files in this order:

1. `models.py` — `SUPPORTED_SCHEMA_VERSION`, `type_label()`, and frozen dataclasses (`SettingSpec`, `ResolvedSetting`, `LoadedSettings`). Pure data shapes; keep `bool` checked before `int` (`Q1`).
2. `defaults.py` — `default_core_specs()`, registering built-in `project.*` and `safety.*` settings with `safety_rank` callables (`Q2`). Safe place to add new core settings.
3. `validate.py` — `validate_setting_value()`, `read_toml_file()`, and `validate_document()`. Collects every schema, type, typo, and `[messages]` error in one pass before raising (`SET-D3`). Also holds the internal check of `[agents]` and `[teammates]` that the guard and Doctor share (`SET-D6`).
4. `store.py` *(high-stakes policy boundary)* — `SettingsStore` registration, three-layer merge (`default` -> `user` -> `project`), and monotonic safety enforcement.
   - **Invariants:** Project config can tighten `safety.*` (`safety_rank(project) >= safety_rank(baseline)`) but never loosen it; project `[messages]` is always rejected; `catalogue.apply_user_overrides()` runs only after full validation succeeds (`SET-D4`, `Q3`).
   - **Safe edit boundaries:** Adding new core specs or provenance helpers is safe; never bypass `safety_rank` checks or allow project `[messages]`.
   - **Verify:** `test_project_overrides_user_defaults_but_cannot_loosen_safety_or_messages`, `test_validation_catches_typos_bad_types_and_bad_toml_without_guessing`.
5. `toml/render.py` — Stdlib-only TOML emitter (`toml_key`, `toml_value`, `dump_toml`) and config diffing (`diff_config_dicts`). Always verifies emitted TOML with `tomllib.loads()` (`Q9`).
6. `toml/scan.py` — Single-pass lexical scanner (`TomlAssignment`, `line_eol_split`, `parse_toml_key_path`, `find_key_eq`, `scan_toml_segment`, `parse_table_header`) tracking strings, multiline quotes, bracket nesting, and `#` comments (`Q5`, `Q6`).
7. `toml/layout.py` — `TomlLayout` and `scan_toml_layout()`, mapping table spans and key assignments while flagging ambiguous/multiline entries without failing untouched keys (`Q7`).
8. `toml/patch.py` *(high-stakes config editor)* — `patch_toml_preserving_comments()` for conservative in-place updates.
   - **Invariants:** Preserves CRLF/LF and inline `#` comments, refuses unsafe inline tables or multiline edits instead of discarding formatting, and verifies `tomllib.loads(patched) == desired_data` before returning (`SET-D5`, `Q8`).
   - **Safe edit boundaries:** Supporting additional safe single-line types is fine; never remove the parse-back equality check.
   - **Verify:** `test_toml_patch_preserves_comments_crlf_and_refuses_unsafe_inline_tables`.

External callers import the public API (`SUPPORTED_SCHEMA_VERSION`, `LoadedSettings`, `ResolvedSetting`, `SettingSpec`, `SettingsStore`, `diff_config_dicts`, `dump_toml`, `patch_toml_preserving_comments`) from `sk8r.core.settings` (`__init__.py`).

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `SUPPORTED_SCHEMA_VERSION` | `models.py` | SET-D3 |
| `SettingSpec` | `models.py` | SET-D1, SET-D2, SET-D4 |
| `ResolvedSetting` | `models.py` | SET-D1, SET-D4 |
| `LoadedSettings` | `models.py` | SET-D1, SET-D4 |
| `type_label` | `models.py` | SET-D3, Q1 |
| `default_core_specs` | `defaults.py` | SET-D2, SET-D4, Q2 |
| `validate_setting_value` | `validate.py` | SET-D3, Q1 |
| `read_toml_file` | `validate.py` | SET-D3 |
| `validate_document` | `validate.py` | SET-D3, SET-D4, Q1 |
| `_policy_repair` | `validate.py` | SET-D6 |
| `_PolicyRepair` | `validate.py` | SET-D6 |
| `_is_active_member` | `validate.py` | SET-D6 |
| `SettingsStore` | `store.py` | SET-D1, SET-D2 |
| `SettingsStore.register` | `store.py` | SET-D2 |
| `SettingsStore.register_many` | `store.py` | SET-D2 |
| `SettingsStore.specs` | `store.py` | SET-D2 |
| `SettingsStore.load` | `store.py` | SET-D4, Q2, Q3 |
| `SettingsStore._raise_for_problems` | `store.py` | SET-D3, SET-D4, Q4 |
| `toml_key` | `toml/render.py` | SET-D5 |
| `toml_value` | `toml/render.py` | SET-D5, Q1 |
| `dump_toml` | `toml/render.py` | SET-D5, Q9 |
| `diff_config_dicts` | `toml/render.py` | SET-D5 |
| `TomlAssignment` | `toml/scan.py` | SET-D5, Q7 |
| `line_eol_split` | `toml/scan.py` | SET-D5 |
| `parse_toml_key_path` | `toml/scan.py` | SET-D5 |
| `find_key_eq` | `toml/scan.py` | SET-D5 |
| `scan_toml_segment` | `toml/scan.py` | SET-D5, Q5 |
| `parse_table_header` | `toml/scan.py` | SET-D5, Q6 |
| `TomlLayout` | `toml/layout.py` | SET-D5, Q7 |
| `scan_toml_layout` | `toml/layout.py` | SET-D5, Q6, Q7 |
| `patch_toml_preserving_comments` | `toml/patch.py` | SET-D5, Q8 |
| `_assemble_patched_lines` | `toml/patch.py` | SET-D5 |

## Conscious decisions

### SET-D1: Eight focused files separating schema/store from TOML rendering, scanning, layout, and patching

- **Where:** `models.py`, `defaults.py`, `validate.py`, `store.py`, `toml/render.py`, `toml/scan.py`, `toml/layout.py`, `toml/patch.py`, `__init__.py`.
- **Problem:** Placing setting schemas, layered validation/merging, TOML lexical scanning/rendering, and comment-preserving patching into one file blurs safety boundaries and would exceed the repository's 300-line file limit.
- **Chosen design:** Split the package into eight single-responsibility modules — data shapes (`models.py`), built-in core specs (`defaults.py`), validation (`validate.py`), layered store (`store.py`), TOML emission & diffing (`toml/render.py`), lexical scanning (`toml/scan.py`), layout analysis (`toml/layout.py`), and comment-preserving patching (`toml/patch.py`) — with `__init__.py` re-exporting the curated public surface. `[Intent]`
- **Ruled out:** Combining `toml/scan.py` and `toml/patch.py` into a single TOML editing module, which would exceed the 300-line ceiling and tangle character-level quoting/scanning with layout assembly and post-patch verification.
- **Limits & failure modes:** Internal helper functions across submodules (`type_label`, `validate_setting_value`, `default_core_specs`, `toml_key`, `toml_value`, `line_eol_split`, `parse_toml_key_path`, `find_key_eq`, `scan_toml_segment`, `parse_table_header`, `scan_toml_layout`) are public module symbols without leading underscores even though `__init__.py` does not re-export them.
- **Reconsider if:** Any of the eight modules approaches the 300-line limit or takes on a second unrelated responsibility.

### SET-D2: Explicit schema registration with per-owner isolation and reserved `messages` section

- **Where:** `models.py` (`SettingSpec`), `defaults.py` (`default_core_specs`), `store.py` (`SettingsStore`, `SettingsStore.register`, `SettingsStore.register_many`, `SettingsStore.specs`).
- **Problem:** Core and extensions need to contribute typed settings with defaults and constraints without allowing an extension to overwrite another owner's keys or collide with user message wording overrides.
- **Chosen design:** `SettingsStore.__init__()` registers `default_core_specs()` (`project.name`, `project.kind`, `project.mode`, `project.records_branch`, `project.plan`, `project.log`, `project.handoffs`, `project.share_handoffs`, `safety.guard_level`, `safety.allow_external_writes`, all with `owner="core"`). `register()` rejects empty section or key names, forbids registering any setting under section `"messages"`, and raises `SettingsError` if another owner already registered `section.key` while allowing the same owner to re-register its own spec. `specs()` returns registered specs in sorted `(section, key)` order. `[Intent]` `[Tested: test_all_seven_extension_points_and_broken_extension_isolation]` `[Tested: test_validation_catches_typos_bad_types_and_bad_toml_without_guessing]`
- **Ruled out:** Passing unknown keys through unvalidated, or last-writer-wins cross-owner replacement, which hides configuration typos and allows an extension to silently redefine core settings.
- **Evidence:** `test_all_seven_extension_points_and_broken_extension_isolation`, `test_all_seven_core_parts_work_together_in_isolated_worktree`, and `test_validation_catches_typos_bad_types_and_bad_toml_without_guessing` register extension specs and load settings against them. `[Tested: test_all_seven_extension_points_and_broken_extension_isolation]` `[Tested: test_all_seven_core_parts_work_together_in_isolated_worktree]`
- **Limits & failure modes:** Cross-owner collision rejection, empty section/key rejection, and reserving `"messages"` inside `register()` are not directly exercised by dedicated unit tests. `[Untested]` `register()` mutates `SettingsStore._specs` in place without locking.

### SET-D3: Strict, collect-all-problems validation with close-match typo hints and schema-version gating

- **Where:** `models.py` (`SUPPORTED_SCHEMA_VERSION`, `type_label`), `validate.py` (`validate_setting_value`, `read_toml_file`, `validate_document`), `store.py` (`SettingsStore._raise_for_problems`).
- **Problem:** Stopping on the first configuration error forces repeated edit-retry cycles, while silently ignoring unknown keys, accepting `bool` where `int` is expected, or ignoring a future `schema_version` masks broken or incompatible configs.
- **Chosen design:**
  1. `read_toml_file()` maps I/O failures (`core.05c`), invalid UTF-8 (`core.05d`), and `tomllib.TOMLDecodeError` (`core.05e`) into `SettingsError`.
  2. `validate_document()` inspects the full document and accumulates every problem before raising: checks `schema_version` (`bool` rejected, `> SUPPORTED_SCHEMA_VERSION` renders `core.05f`, `< 1` rejected), reports unknown sections and keys with a single `difflib.get_close_matches(..., n=1)` suggestion (`core.06b.did_you_mean`) or the full allowed list (`core.06b.expected`), and validates each known key through `validate_setting_value()`.
  3. `validate_setting_value()` separates `bool` from `int`, enforces `min_value`/`max_value`, non-empty/single-line constraints, `_NAME_RE` (`^[A-Za-z0-9][A-Za-z0-9_-]*$`), allowed `choices`, `validate_relative_path()` for `kind="path"`, `validate_glob_pattern()` for `kind="pattern"`, duplicate-free string lists for `kind="list_str"`, and optional per-spec `validator` callbacks.
  4. `_raise_for_problems()` attaches all collected messages to `SettingsError.problems` (`core.05a` for one problem, `core.05b` for multiple). `[Intent]` `[Tested: test_validation_catches_typos_bad_types_and_bad_toml_without_guessing]`
  5. Project files may carry the workspace policy tables `[agents]` and `[teammates]` without failing validation; unless a settings provider owns one of those sections, `validate_document()` leaves their contents out of runtime settings so loading a project grants no permissions. Misspelled sections, non-table values, and unregistered policy sections in user defaults still fail validation. `[Tested: test_workspace_policy_is_separate_from_runtime_settings]`
- **Ruled out:** Fail-fast validation that aborts on the first invalid key, or permissive parsing that silently drops unknown keys.
- **Evidence:** `test_validation_catches_typos_bad_types_and_bad_toml_without_guessing` feeds a TOML file containing `schema_version = 99`, unknown key `plna`, unsafe path `plan = "../up.md"`, and `limit = true`, verifies at least four problems are reported together with `"did you mean `plan`"` and `"whole number"`, and checks invalid UTF-8 bytes raise `SettingsError`. `[Tested: test_validation_catches_typos_bad_types_and_bad_toml_without_guessing]`
- **Limits & failure modes:**
  - Validation runs layer by layer: if user defaults fail validation, `load()` raises before validating the project file.
  - `kind="pattern"`, `kind="list_str"`, `min_value`/`max_value` bounds, `single_line`, `schema_version < 1`, and custom `spec.validator` callbacks do not yet have dedicated unit tests. `[Untested]`

### SET-D4: Three-layer precedence (`default` -> `user` -> `project`) with monotonic safety enforcement and user-only `messages`

- **Where:** `models.py` (`SettingSpec`, `ResolvedSetting`, `LoadedSettings`), `defaults.py` (`default_core_specs`), `validate.py` (`validate_document`), `store.py` (`SettingsStore.load`).
- **Problem:** A project's `sk8r.toml` should configure project metadata and may tighten safety settings, but must not weaken a user's safety baseline or rewrite user-facing message wording via `[messages]`. Callers also need to report which layer supplied each effective value.
- **Chosen design:**
  1. `SettingsStore.load()` initializes all registered specs from defaults (`source="default"`, copying `list` defaults with `list(spec.default)`), overlays validated user defaults (`allow_messages=True`, `source="user"`, while rejecting `guard.*` message IDs so personal wording overrides cannot alter guard refusals), and overlays validated project settings (`allow_messages=False`, `source="project"`).
  2. For any spec with a `safety_rank` callable (`safety.guard_level`: `off=0 < soft=1 < strict=2`; `safety.allow_external_writes`: `True=0 < False=1`), if the project value has `safety_rank(val) < safety_rank(baseline_val)`, `load()` records a `core.06s` violation instead of applying it. When safety violations are the only project errors, `_raise_for_problems()` raises `SafetyLooseningError` (subclass of `SettingsError`).
  3. Only after both layers validate cleanly does `load()` call `self.catalogue.apply_user_overrides(message_overrides)`, while `MessageCatalogue.render_for_log()` remains anchored to default wording.
  4. `load()` returns a frozen `LoadedSettings` carrying `values`, `sources`, `message_overrides`, and a sorted `resolved` tuple of `ResolvedSetting` records (`is_safety = spec.safety_rank is not None`). `[Intent]` `[Tested: test_project_overrides_user_defaults_but_cannot_loosen_safety_or_messages]` `[Tested: test_one_go_setup_drift_binding_local_mode_and_external_permission]`
- **Ruled out:** Allowing project files to loosen `safety.*` settings with a warning or to define `[messages]` overrides; merging raw dicts without per-key provenance.
- **Evidence:** `test_project_overrides_user_defaults_but_cannot_loosen_safety_or_messages` verifies user defaults + project overrides, `catalogue.render()` vs `catalogue.render_for_log()`, `SafetyLooseningError` on `guard_level: "strict" -> "soft"`, and `SettingsError` on project `[messages]`; `test_one_go_setup_drift_binding_local_mode_and_external_permission` confirms setup planning also rejects safety loosening. `[Tested: test_project_overrides_user_defaults_but_cannot_loosen_safety_or_messages]` `[Tested: test_one_go_setup_drift_binding_local_mode_and_external_permission]`
- **Limits & failure modes:**
  - `LoadedSettings` is a frozen dataclass, but its `values`, `sources`, and `message_overrides` attributes are mutable `dict`s (and `list_str` values inside `values` are mutable `list`s).
  - If a project file triggers *both* regular validation problems and safety loosening violations, `_raise_for_problems()` combines them into a plain `SettingsError` rather than `SafetyLooseningError`. `[Untested]`
  - `load()` replaces `self.catalogue`'s active overrides in place; a subsequent `load()` without user defaults clears prior overrides on that shared `MessageCatalogue`. `[Untested]`
  - If both `user_data` and `user_defaults_path` (or `project_data` and `project_config_path`) are passed, `*_data` wins and the path is ignored; a nonexistent path is silently treated as `{}`.

### SET-D5: Zero-dependency TOML emission and conservative comment-preserving patching with parse-back verification

- **Where:** `toml/render.py` (`toml_key`, `toml_value`, `dump_toml`, `diff_config_dicts`), `toml/scan.py` (`TomlAssignment`, `line_eol_split`, `parse_toml_key_path`, `find_key_eq`, `scan_toml_segment`, `parse_table_header`), `toml/layout.py` (`TomlLayout`, `scan_toml_layout`), `toml/patch.py` (`patch_toml_preserving_comments`, `_flatten_updates`, `_assemble_patched_lines`).
- **Problem:** `sk8r` has zero third-party runtime dependencies (`dependencies = []` in `pyproject.toml`), and Python's stdlib `tomllib` only reads TOML. Re-writing `sk8r.toml` from parsed dicts destroys comments, key order, and CRLF endings, whereas naive text replacement corrupts `#` inside strings, multiline values, or inline tables.
- **Chosen design:**
  1. `toml/render.py` implements minimal serialization (`toml_key`, `toml_value`, `dump_toml` — verified via `tomllib.loads()`), while `toml/scan.py` provides a single-pass lexical scanner (`line_eol_split`, `parse_toml_key_path`, `find_key_eq`, `scan_toml_segment`, `parse_table_header`) that tracks single-line strings, `"""`/`'''` multiline strings, `[`/`{` nesting depth, `#` comments outside strings, and `[table]` vs `[[array]]` headers.
  2. `patch_toml_preserving_comments()` computes added or modified leaf paths via `_flatten_updates()` (returning `raw_text` unchanged when there are no updates), preserves CRLF vs LF for inserted lines (`"\r\n" if "\r\n" in raw_text else "\n"`), scans the file into `TomlLayout` via `scan_toml_layout()`, and replaces existing single-line values strictly across `[val_start:val_end]` so indentation and trailing `#` comments survive untouched.
  3. New root keys are inserted before the first `[table]` header (above any blank lines immediately preceding it), new keys for existing sections are inserted after that section's last line, and missing sections are appended at the end.
  4. Any update touching a multiline value, inline table, duplicate/ambiguous key, ancestor assignment/inline table, unparseable line/header, or unterminated multiline construct raises `SetupError` asking for a manual edit instead of discarding formatting.
  5. Before returning, `patch_toml_preserving_comments()` re-parses the patched text with `tomllib.loads()` and requires `verified == desired_data`, raising `SetupError` on syntax errors or semantic drift. `[Intent]` `[Tested: test_toml_patch_preserves_comments_crlf_and_refuses_unsafe_inline_tables]`
- **Ruled out:**
  - Adding an external round-trip TOML dependency (such as `tomlkit`), which conflicts with `sk8r`'s zero-dependency core packaging.
  - Overwriting existing `sk8r.toml` files via `dump_toml()` on updates, which drops all user comments and formatting.
  - Flattening inline tables or multiline constructs into single-line assignments, which silently discards hand-crafted formatting.
- **Evidence:** `test_toml_patch_preserves_comments_crlf_and_refuses_unsafe_inline_tables` proves CRLF preservation (no `\r\r\n`), intact inline `#` comments, intact `#` and escaped quotes inside quoted strings, and refusal with `SetupError` (leaving the file unchanged) when `[project]` is an inline table. `[Tested: test_toml_patch_preserves_comments_crlf_and_refuses_unsafe_inline_tables]`
- **Limits & failure modes:**
  - `_flatten_updates()` only emits additions and value changes, never deletions; if `desired_data` omits a key present in `existing_data`, the final `verified != desired_data` check rejects the patch with `SetupError`. `[Untested]`
  - `toml_value()` does not serialize dicts (raises `SetupError`), dates/times, or non-finite floats (`nan`/`inf` produce invalid TOML tokens rejected by `tomllib.loads()`). `[Untested]`
  - `toml_key()` tests bare-key characters with Python's `str.isalnum()`, which accepts non-ASCII Unicode letters/digits even though TOML 1.0 bare keys permit only ASCII `[A-Za-z0-9_-]`; non-ASCII keys would fail `tomllib.loads()` verification. `[TOML 1.0 spec]` `[Untested]`
  - Mixed CRLF/LF input files keep existing lines' endings unchanged while emitting newly inserted lines with `\r\n`.
  - `diff_config_dicts()` reports `(removed)` entries for preview display, even though `patch_toml_preserving_comments()` does not perform key removal.

### SET-D6: One check of the agent policy, with fixed repair text

- **Where:** `validate.py` (`_policy_repair`, `_PolicyRepair`, `_is_active_member`).
- **Problem:** A hook said `sk8r.toml` had a bad setting and pointed to `sk8r guard check`, which hides private details and so couldn't name the setting either. Doctor's settings check skipped the policy tables.
- **Chosen design:** `_policy_repair()` returns the first problem in `[agents]` or `[teammates]` as a `_PolicyRepair` member, or `None`. Each member is a fixed sentence that names the setting and never quotes its value. The [guard](../guard.md#guard-d3-actionable-refusals-and-private-decision-metadata) puts it in its refusal, and [Doctor](doctor.md#doc-d7-name-the-setting-never-its-value) in its finding. It only judges: loading settings still grants no permissions (`SET-D3`). `[Intent]` `[Tested: test_guard_cli_keeps_private_details_out_of_text_and_json]` `[Tested: test_doctor_names_invalid_settings_without_values]`
- **Limits & failure modes:** It reports one problem at a time, so a second one shows up after the first is fixed. `SYNTAX` is set by the guard when the file can't be parsed.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `validate_setting_value` | Checks `isinstance(value, bool)` before `isinstance(value, int)` (mirrored in `type_label`, `toml_value`, and `schema_version` validation) | In Python `bool` subclasses `int`; without the explicit guard, `true`/`false` would pass integer validation as `1`/`0` or serialize as integers |
| Q2 | `default_core_specs` | Uses `_bool_false_is_stricter` (`False -> 1`, `True -> 0`) on `safety.allow_external_writes` alongside `_guard_level_rank` (`off=0 < soft=1 < strict=2`) on `safety.guard_level` | Higher rank always means stricter, allowing `SettingsStore.load()` to apply one uniform `safety_rank(val) < safety_rank(baseline)` loosening check |
| Q3 | `SettingsStore.load` | Copies default `list` values via `list(spec.default)` and calls `self.catalogue.apply_user_overrides()` only after both layers validate cleanly | Stops caller mutations to `LoadedSettings.values` from corrupting spec defaults, and ensures a failed load never leaves partial message overrides active |
| Q4 | `SettingsStore._raise_for_problems` | Raises `SafetyLooseningError` only when `safety_problems` is non-empty and `project_problems` is empty; single-problem errors format `f"sk8r: `{file_label}`: {problems[0]}."` directly with `message_id="core.05a"` | Avoids misclassifying files with schema/type errors as pure safety-loosening errors, and avoids duplicating key labels already included in each problem string |
| Q5 | `scan_toml_segment` | Consumes up to two extra consecutive quotes (`extra < 2`) after a closing `"""` or `'''`, and records `comment_idx` only when `bracket_depth == 0` | Matches TOML's rule allowing 1–2 trailing quotes at the end of a multiline string, and prevents `#` comments inside multiline arrays or inline tables from truncating `val_end` |
| Q6 | `parse_table_header` | Returns `(True, None)` for `[[array.of.tables]]` headers so `scan_toml_layout()` sets `current_section = None` and ignores assignments inside array tables | Repeated `[[...]]` tables share the same key path, so mapping assignments by dotted path alone cannot safely identify a single target |
| Q7 | `scan_toml_layout` | Records `ambiguous=(full_path in assignments)` during scanning and defers raising `SetupError` until `patch_toml_preserving_comments()` actually updates that path | Lets untouched multiline values, inline tables, or duplicate/complex constructs remain in a user's `sk8r.toml` without blocking unrelated edits |
| Q8 | `patch_toml_preserving_comments` | Checks every strict prefix `full_path[:depth]` against `layout.assignments` before inserting a key, and re-parses the output with `tomllib.loads()` to assert `verified == desired_data` | Refuses adding keys into an existing inline table like `project = { ... }`, and guarantees any scanner edge case raises `SetupError` instead of writing broken TOML |
| Q9 | `dump_toml` | Emits root scalars before any `[table]` header, omits empty intermediate `[a]` headers when only nested sub-tables exist, and verifies the output with `tomllib.loads()` | Keys placed after a `[table]` header in TOML belong to that table rather than the root; round-trip parsing catches invalid TOML before callers write it |

## Verification & honest gaps

**Proven in `tests/test_settings_records.py`, `tests/test_setup_connection.py`, and `tests/test_core_e2e.py`:**

- `test_project_overrides_user_defaults_but_cannot_loosen_safety_or_messages` — user defaults + project overrides, `MessageCatalogue.render()` vs `render_for_log()`, `SafetyLooseningError` when project loosens `safety.guard_level`, and `SettingsError` when project sets `[messages]`.
- `test_validation_catches_typos_bad_types_and_bad_toml_without_guessing` — multi-problem reporting for future `schema_version`, unknown-key typo suggestion (`did you mean \`plan\``), unsafe relative path, `bool`-for-`int` rejection, and invalid UTF-8 file rejection.
- `test_toml_patch_preserves_comments_crlf_and_refuses_unsafe_inline_tables` — CRLF preservation (no `\r\r\n`), inline `#` comment preservation, `#` and escaped quotes inside quoted strings, and refusal with `SetupError` when targeting an inline table.
- `test_one_go_setup_drift_binding_local_mode_and_external_permission` — `SafetyLooseningError` triggered during setup planning against a stricter baseline.
- `test_all_seven_extension_points_and_broken_extension_isolation` and `test_all_seven_core_parts_work_together_in_isolated_worktree` — extension `SettingSpec` registration and loading alongside core settings.

**Remaining untested or known-limit edges:**

- `SettingsStore.register()` rejection paths: empty section/key, reserved `"messages"` section, cross-owner collision, and same-owner re-registration.
- `validate_setting_value()` branches for `kind="pattern"`, `kind="list_str"` (including duplicate detection), `min_value`/`max_value`, `single_line`, `schema_version < 1`, and custom `spec.validator` callbacks.
- `safety.allow_external_writes` loosening rejection (`False -> True`), and mixed project errors (both non-safety validation problems and safety loosening raising `SettingsError` rather than `SafetyLooseningError`).
- `patch_toml_preserving_comments()` refusal paths for multiline values, duplicate/ambiguous keys, unterminated multiline strings, array-of-tables headers, and key removals (`verified != desired_data`).
- `toml/render.py` edge cases: non-ASCII keys under `toml_key()` (`str.isalnum()`), non-finite floats (`nan`/`inf`), unsupported value types, and standalone `diff_config_dicts()` `(removed)` output.
- Shared `MessageCatalogue` override reset behavior when calling `SettingsStore.load()` multiple times on one store instance.
