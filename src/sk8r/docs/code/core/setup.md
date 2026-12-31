# Core Setup (`sk8r.core.setup`)

## Summary

`sk8r.core.setup` plans, previews, and applies initial and repeat project setup (`sk8r.toml`, `TODO.md`, `log.md`, plus registered extension steps) in a single two-phase flow.

Library callers pass the setup mode directly. The [CLI](../cli.md) asks for a mode when it finds no existing configuration, so the caller chooses where `sk8r.toml` goes. Project mode creates or updates it in the worktree. Local mode keeps it in the state directory.

After local setup, `sk8r doctor` follows it by itself. If you chose a `--state-dir`, pass the same one. Doctor checks the state directory’s `sk8r.toml` first in local mode and falls back to the project’s settings file if the local one is absent.

Every setup run produces an immutable `SetupPlan` bound to a specific project root, state directory, and SHA-256 approval digest. Applying a plan requires explicit confirmation, checks every target for drift under the workspace write lock before writing, enforces `local`-mode isolation so project files stay untouched, and requires an explicit opt-in before writing to any path outside the project.

**Layout:** Package (`setup/`) divided into pure data shapes (`models.py`), plan binding & drift checks (`validate.py`), core file planner (`core.py`), the saved local setup (`local.py`), and `SetupEngine` orchestration (`engine.py`).

## Minimal runnable example

Run with `sk8r` installed (or `src` on `PYTHONPATH`) (uses a temporary folder only):

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.core.setup import SetupEngine

with TemporaryDirectory() as folder:
    root = Path(folder) / "day-trip"
    root.mkdir()
    engine = SetupEngine(root, state_dir=Path(folder) / "state")
    options = dict(mode="project", project_name="day-trip", guard_choice="strict")
    plan = engine.plan_setup(**options)
    print(*plan.preview_lines(), sep="\n")
    assert engine.apply_setup(plan, confirm_fn=lambda _: False).cancelled
    assert not list(root.iterdir())

    # Simulated consent only for these temporary files.
    result = engine.apply_setup(plan, confirm_fn=lambda _: True)
    assert len(result.applied) == 3
    assert {p.name for p in root.iterdir()} == {"sk8r.toml", "TODO.md", "log.md"}
    assert engine.plan_setup(**options).is_empty
```

## Reading order & file guide

Read the five implementation files in this order:

1. `models.py` — Pure mode/guard constants (`VALID_MODES`, `VALID_GUARD_CHOICES`) and frozen dataclasses (`SetupContext`, `PlannedAction`, `SetupStep`, `SetupStepFailure`, `SetupPlan`, `SetupResult`). Safe to extend with preview/display helpers; contains no disk I/O.
2. `validate.py` *(high-stakes safety boundary)* — `compute_plan_digest()`, `resolve_action_target()`, `classify_action()`, `verify_plan_binding()`, and `verify_no_drift()`.
   - **Invariants:** Every plan is cryptographically bound to `(project_root, state_dir, mode, guard_choice, actions, before_snapshots)`; `local` mode refuses any project-scoped target; `verify_no_drift()` must run inside `writer.lock("write")` before any write occurs (`SETUP-D2`, `SETUP-D3`).
   - **Safe edit boundaries:** Adding new fields to `compute_plan_digest()` is safe; never relax `resolve_action_target()` symlink/local-mode gates or weaken `verify_no_drift()`.
   - **Verify:** `test_one_go_setup_drift_binding_local_mode_and_external_permission`.
3. `core.py` — `render_initial_plan()` and `plan_core_setup_actions()`. Validates merged settings through `SettingsStore.load()` before proposing `sk8r.toml`, preserves comments/CRLF via `patch_toml_preserving_comments()`, and never overwrites existing `TODO.md` or `log.md` (`SETUP-D4`, `Q1`).
4. `local.py` — `has_saved_local_setup()` and `plan_local_switch_off()`. Finds a saved local setup and plans the step that switches it off (`SETUP-D7`).
5. `engine.py` *(high-stakes orchestration engine)* — `SetupEngine` (`register_step`, `plan_setup`, `apply_setup`, `_apply_action`).
   - **Invariants:** Non-core step planner failures are isolated and reported while core errors fail fast (`SETUP-D5`); `apply_setup()` verifies plan binding first, requires `allow_external=True` for external writes, requires confirmation, and runs drift checks + writes under `writer.lock("write")` (`SETUP-D2`, `SETUP-D3`, `SETUP-D6`).
   - **Safe edit boundaries:** Registering new steps or adjusting user-facing status text is safe; never bypass confirmation, `allow_external`, or lock-held drift checks.
   - **Verify:** `test_one_go_setup_drift_binding_local_mode_and_external_permission`, `test_all_seven_extension_points_and_broken_extension_isolation`, `test_all_seven_core_parts_work_together_in_isolated_worktree`.

External callers import the public API (`VALID_GUARD_CHOICES`, `VALID_MODES`, `PlannedAction`, `SetupContext`, `SetupEngine`, `SetupPlan`, `SetupResult`, `SetupStep`, `SetupStepFailure`, and `patch_toml_preserving_comments`) from `sk8r.core.setup` (`__init__.py`).

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `VALID_MODES` | `models.py` | SETUP-D2, SETUP-D3 |
| `VALID_GUARD_CHOICES` | `models.py` | SETUP-D2 |
| `SetupContext` | `models.py` | SETUP-D1, SETUP-D2 |
| `PlannedAction` | `models.py` | SETUP-D1, SETUP-D2, Q3 |
| `SetupStep` | `models.py` | SETUP-D1, SETUP-D5 |
| `SetupStepFailure` | `models.py` | SETUP-D5 |
| `SetupPlan` | `models.py` | SETUP-D2 |
| `SetupPlan.is_empty` | `models.py` | SETUP-D2, Q8 |
| `SetupPlan.destination_for` | `models.py` | Q7 |
| `SetupPlan.preview_lines` | `models.py` | SETUP-D2, Q7 |
| `SetupPlan.shared_files` | `models.py` | SETUP-D8 |
| `SharedFile` | `models.py` | SETUP-D8 |
| `SharedFile.text` | `models.py` | SETUP-D8 |
| `LOCAL_CONFIG_NAME` | `local.py` | SETUP-D7 |
| `has_saved_local_setup` | `local.py` | SETUP-D7 |
| `plan_local_switch_off` | `local.py` | SETUP-D7 |
| `SetupResult` | `models.py` | SETUP-D2 |
| `compute_plan_digest` | `validate.py` | SETUP-D2, Q4 |
| `resolve_action_target` | `validate.py` | SETUP-D3, Q7 |
| `classify_action` | `validate.py` | SETUP-D2, SETUP-D5, Q3 |
| `validated_external_paths` | `validate.py` | SETUP-D3 |
| `verify_plan_binding` | `validate.py` | SETUP-D2, Q4 |
| `verify_no_drift` | `validate.py` | SETUP-D2, Q5 |
| `render_initial_plan` | `core.py` | SETUP-D1, SETUP-D4 |
| `plan_core_setup_actions` | `core.py` | SETUP-D1, SETUP-D3, SETUP-D4, Q1 |
| `SetupEngine` | `engine.py` | SETUP-D1, SETUP-D2 |
| `SetupEngine.set_settings_store` | `engine.py` | SETUP-D4, SETUP-D5 |
| `SetupEngine.set_step_failure_callback` | `engine.py` | SETUP-D5 |
| `SetupEngine.register_step` | `engine.py` | SETUP-D5 |
| `SetupEngine.steps` | `engine.py` | SETUP-D1, SETUP-D5 |
| `SetupEngine.plan_setup` | `engine.py` | SETUP-D2, SETUP-D3, SETUP-D5, Q2 |
| `SetupEngine.apply_setup` | `engine.py` | SETUP-D2, SETUP-D3, Q8 |
| `SetupEngine._apply_action` | `engine.py` | SETUP-D3, SETUP-D6, Q6 |

## Conscious decisions

### SETUP-D1: Split by job, with `core.setup` registered as the first `SetupStep`

- **Where:** `models.py`, `validate.py`, `core.py`, `local.py`, `engine.py`, `__init__.py`.
- **Problem:** Mixing data shapes, core `sk8r.toml`/`TODO.md`/`log.md` templates, and plan/apply orchestration in one module blurs boundaries between core file policies and generic step execution, and risks hitting the repository file-size limit.
- **Chosen design:** Split into pure data models (`models.py`), plan binding and drift validation (`validate.py`), core file planning (`core.py`), the saved local setup (`local.py`), and `SetupEngine` orchestration (`engine.py`). `SetupEngine.__init__()` registers `core.setup` as the first entry in `self._steps` so core setup flows through the same action classification, preview, digest, and drift-checking pipeline as extension steps. `__init__.py` re-exports the setup API alongside `patch_toml_preserving_comments` from `sk8r.core.settings.toml.patch`. `[Intent]`
- **Ruled out:** Hard-coding core file writes directly inside `SetupEngine.plan_setup()` / `apply_setup()`, which would duplicate snapshot, preview, and drift logic separately from registered `SetupStep`s.
- **Limits & failure modes:** Because `core.setup` is special-cased inside `plan_setup()` to receive `user_defaults_path` and `user_data` (see Q2), extension steps cannot receive those overrides via `SetupContext`, and every step added with `register_step()` runs after `core.setup` in registration order.
- **Reconsider if:** Extension steps ever need ordering constraints (dependencies/priorities) or direct access to `user_defaults_path` / `user_data`.

### SETUP-D2: Two-phase plan-and-apply with confirmation, plan binding, approval digest, and locked drift detection

- **Where:** `models.py` (`VALID_MODES`, `VALID_GUARD_CHOICES`, `SetupPlan`, `SetupResult`), `validate.py` (`compute_plan_digest`, `classify_action`, `verify_plan_binding`, `verify_no_drift`), `engine.py` (`SetupEngine.plan_setup`, `SetupEngine.apply_setup`).
- **Problem:** Writing project files without a preview removes user consent; applying a plan created for another project or mutated after preview breaks approval; and applying a stale plan after a human or another tool modifies a target file would silently overwrite newer work.
- **Chosen design:**
  1. `plan_setup()` validates `mode` (`VALID_MODES`) and `guard_choice` (`VALID_GUARD_CHOICES`), classifies every action in `classify_action()` (recording a full `FileSnapshot(..., include_hash=True)` for writes and marking byte-identical targets `already_done`), and signs the pending action list with `compute_plan_digest()` (SHA-256 over canonical `sort_keys=True` JSON of context paths, mode, guard choice, tools, action metadata, content hashes, and before-snapshots).
  2. `apply_setup()` calls `verify_plan_binding()` (checking resolved `project_root`, expected `state_dir`, and recomputed `plan_digest`), returns early on `plan.is_empty` or `dry_run=True`, enforces `confirmed=True` or a truthy `confirm_fn(plan)` (raising `ConfirmationRequiredError` when neither is provided, or returning `cancelled=True` when `confirm_fn` returns `False`), acquires `self.writer.lock("write")`, and verifies `verify_no_drift()` across all pending actions before executing any write. Each `write_file` and `external_write` also forwards `expected_snapshot=action.before_snapshot` to `SafeFileWriter.write_bytes()`. `[Intent]` `[Tested: test_one_go_setup_drift_binding_local_mode_and_external_permission]`
- **Ruled out:** Single-step write-immediately setup without a bound `SetupPlan`, or applying actions without re-checking snapshots under the write lock.
- **Evidence:** `test_one_go_setup_drift_binding_local_mode_and_external_permission` proves unconfirmed `apply_setup()` raises `ConfirmationRequiredError`, applying a plan to a different `SetupEngine` raises `SetupError`, creating `TODO.md` between plan and apply raises `SetupDriftError`, applying a fresh plan writes all 3 core files, and re-planning returns `plan.is_empty is True`. `[Tested: test_one_go_setup_drift_binding_local_mode_and_external_permission]`
- **Limits & failure modes:**
  - `apply_setup()` executes actions sequentially inside `self.writer.lock("write")` rather than as an all-or-nothing multi-file transaction: if a later action fails mid-apply, earlier actions stay written on disk (earlier project writes are recorded for `UndoStore`, not rolled back automatically). `[Untested]`
  - `compute_plan_digest()` hashes paths, mode, guard choice, tools, action metadata, `content_sha256`, and `before_snapshot`, but omits `project_name`, `project_kind`, `description`, `changes`, `skipped`, and `failures`; mutating display-only fields without changing action targets or content bytes does not invalidate `plan_digest`. `[Untested]`

### SETUP-D3: Local-mode worktree isolation and explicit opt-in for external writes

- **Where:** `validate.py` (`resolve_action_target`), `core.py` (`plan_core_setup_actions`), `engine.py` (`SetupEngine.plan_setup`, `SetupEngine.apply_setup`, `SetupEngine._apply_action`).
- **Problem:** Users running in `local` mode expect zero files created or modified inside the project worktree. Separately, extension steps (such as AI tool integrations) may propose `external_write` actions targeting files outside both `project_root` and `state_dir`.
- **Chosen design:**
  - `SetupEngine.__init__()` verifies that any injected `SafeFileWriter` matches both `self.project_root` and `self.state_dir`, and `apply_setup()` verifies `self.writer.state_dir == plan.context.state_dir` before writing.
  - `plan_setup()` resolves `effective_state` via `resolve_state_dir(self.project_root, state_dir=self._explicit_state_dir, local_mode=(mode == "local"))`, which raises `UnsafePathError` (`core.09d`) when `local` mode has no `.git` folder and no explicit external `state_dir`, or when an explicit `state_dir` (or auto-discovered `gitdir:`) lies inside the project worktree.
  - In `local` mode, `plan_core_setup_actions()` writes `sk8r.toml` with `local_state=True` (into `state_dir`) and skips the plan and log files.
  - `resolve_action_target()` rejects any project-scoped (`not action.local_state`) action when `ctx.mode == "local"` with `UnsafePathError` (`core.09d`), rejects any `external_write` in `local` mode whose resolved destination lies inside `ctx.project_root` (`is_inside_worktree()`), checks project/local targets with `validate_relative_path()` and `resolve_project_path(..., check_target_symlink=True)`, and requires `external_write` destinations to be absolute and not symlinks/reparse points (`is_link_or_reparse()`).
  - External writes require **both** `safety.allow_external_writes = true` (evaluated during `plan_setup()` with effective settings and bound into `SetupPlan.allow_external_writes` + `plan_digest`) **and** explicit `allow_external=True` in `apply_setup()`, validated against `validated_external_paths(plan)` (`SetupError`, `core.08b`). `[Intent]` `[Tested: test_one_go_setup_drift_binding_local_mode_and_external_permission]` `[Tested: test_setup_configured_plan_log_local_external_and_writer_ownership]`
- **Ruled out:** Falling back to `.sk8r-state` inside the project worktree in `local` mode, or letting general `confirmed=True` approve writes outside the project without a separate `allow_external=True` flag.
- **Evidence:** `test_one_go_setup_drift_binding_local_mode_and_external_permission` confirms `SetupEngine(local_root).plan_setup(mode="local", ...)` without `.git` or `state_dir` raises `UnsafePathError`, and with an external `state_dir` plus an `external_write` step, `allow_external=False` raises `SetupError`, `allow_external=True` writes `external.json`, and `local_root` remains empty. `[Tested: test_one_go_setup_drift_binding_local_mode_and_external_permission]`
- **Limits & failure modes:**
  - `resolve_action_target()` checks `is_link_or_reparse(ext)` on the external leaf path itself; symlinked ancestor directories of `ext_target.parent` are not rejected because `_apply_action()` creates `SafeFileWriter(ext_target.parent, ...)` rooted at `ext_target.parent`. `[Untested]`
  - External writes return immediately from `_apply_action()` after calling `SafeFileWriter(ext_target.parent, state_dir=plan.context.state_dir).write_bytes(..., lock_held=True)`, so they bypass both `self.writer`'s commit callback and `self.undo.record_receipt()`; project undo does not revert external files. `[Untested]`

### SETUP-D4: Comment- and EOL-preserving `sk8r.toml` updates with pre-write settings validation

- **Where:** `core.py` (`plan_core_setup_actions`), `engine.py` (`SetupEngine.set_settings_store`), `__init__.py` (`patch_toml_preserving_comments`).
- **Problem:** Re-running setup on an existing `sk8r.toml` must preserve user comments, formatting, CRLF/LF line endings, and extension-defined keys while still validating the merged configuration — including preventing safety loosening against personal defaults — before proposing or writing bytes.
- **Chosen design:** If `sk8r.toml` already exists, `plan_core_setup_actions()` captures `before_snapshot` bound to the exact bytes read before parsing with `tomllib.loads()`, deep-copies the dict, and updates only `schema_version` (via `setdefault`), `project.{name, kind, mode}`, and `safety.guard_level` (preserving existing `project.name` / `project.kind` when `ctx` leaves them `None`). It validates the merged dict via `settings.load(user_defaults_path=..., user_data=..., project_data=merged)` before generating output, and uses the configured `project.plan` and `project.log` paths (rather than hardcoded `TODO.md`/`log.md`) when planning the initial plan and log files. When `diff_config_dicts(existing_data, merged)` is empty, it keeps `existing_raw_bytes` and sets `already_done=True`; otherwise it calls `patch_toml_preserving_comments()`, which updates supported keys in place and raises `SetupError` on multiline values, inline tables, or ambiguous keys instead of stripping formatting. Fresh `sk8r.toml` files are rendered with `dump_toml(merged)`. `[Intent]` `[Tested: test_toml_patch_preserves_comments_crlf_and_refuses_unsafe_inline_tables]` `[Tested: test_one_go_setup_drift_binding_local_mode_and_external_permission]` `[Tested: test_setup_configured_plan_log_local_external_and_writer_ownership]`
- **Ruled out:** Re-dumping the full merged dictionary with `dump_toml()` on updates (which discards comments and line endings), or attempting lossy rewrites of inline tables and multiline TOML assignments.
- **Evidence:** `test_toml_patch_preserves_comments_crlf_and_refuses_unsafe_inline_tables` verifies comments, quoted `#` literals, and `\r\n` endings are preserved without `\r\r\n` corruption while an inline `project = { ... }` table raises `SetupError` and leaves `sk8r.toml` untouched; `test_one_go_setup_drift_binding_local_mode_and_external_permission` verifies loosening `guard_choice` from `"strict"` to `"soft"` raises `SafetyLooseningError` during `plan_setup()`. `[Tested: test_toml_patch_preserves_comments_crlf_and_refuses_unsafe_inline_tables]` `[Tested: test_one_go_setup_drift_binding_local_mode_and_external_permission]`
- **Limits & failure modes:**
  - Pre-existing `TODO.md` and `log.md` are never merged or patched: `plan_core_setup_actions()` sets `already_done=(ctx.project_root / ...).exists()`, leaving any existing files untouched.
  - Validation uses `self.settings`; if extension settings are registered on a separate `SettingsStore`, callers must wire it into the engine via `set_settings_store()` (as `CoreConnection` does) or pass it to `SetupEngine(...)` so custom sections in `sk8r.toml` are recognized.

### SETUP-D5: Extension planner isolation vs. fail-fast core steps

- **Where:** `engine.py` (`SetupEngine.register_step`, `SetupEngine.steps`, `SetupEngine.set_step_failure_callback`, `SetupEngine.plan_setup`), `validate.py` (`classify_action`), `models.py` (`SetupStep`, `SetupStepFailure`).
- **Problem:** Extensions contribute `SetupStep` planners into the shared setup preview. A failing extension planner must not block core setup or healthy extensions, whereas core setup errors (invalid `sk8r.toml`, `SafetyLooseningError`, `UnsafePathError`) must abort planning immediately.
- **Chosen design:** `register_step()` rejects duplicate `step_id`s with `SetupError`. In `plan_setup()`, steps with `step.owner == "core"` execute unwrapped so core errors propagate directly. Steps with `step.owner != "core"` execute inside `try / except Exception`: failures are appended to `SetupPlan.failures` as `SetupStepFailure(step_id, owner, reason)` and reported to `self._on_step_failure(step.owner, f"setup:{step.step_id}", reason)` (used by `CoreConnection` to record extension failures) while remaining steps continue. `[Intent]` `[Tested: test_all_seven_extension_points_and_broken_extension_isolation]`
- **Ruled out:** Catching exceptions from core steps (hiding configuration or safety errors), or allowing an extension planner crash to abort the entire setup preview.
- **Evidence:** `test_all_seven_extension_points_and_broken_extension_isolation` registers a `broken-step` extension raising `ValueError("bad")` alongside a healthy `tiny` extension; `plan_setup()` records 1 entry in `plan.failures`, notifies `CoreConnection.failures()`, and `apply_setup()` still writes `tiny.txt`. `[Tested: test_all_seven_extension_points_and_broken_extension_isolation]`
- **Limits & failure modes:**
  - Isolation wraps only `step.plan_fn(ctx)`: if an extension returns a malformed `PlannedAction` (unknown `kind`, missing `content`, symlink target, or project write in `local` mode), `classify_action()` raises directly and aborts `plan_setup()`. `[Untested]`
  - Isolation checks `step.owner == "core"`, so any custom step registered with `owner="core"` bypasses failure isolation. `[Untested]`

### SETUP-D6: Conditional undo recording to avoid duplicating `SafeFileWriter` commit callbacks

- **Where:** `engine.py` (`SetupEngine._apply_action`).
- **Problem:** Callers such as `CoreEndToEndTests` attach `writer.set_commit_callback(...)` to forward every `SafeFileWriter` receipt to `UndoStore`, whereas a standalone `SetupEngine` creates a `SafeFileWriter` with no commit callback. Always calling `self.undo.record_receipt()` would duplicate undo entries when a callback is attached; never calling it would leave standalone setup writes unrecorded.
- **Chosen design:** After executing a `write_file` or `ensure_dir` action, `_apply_action()` calls `self.undo.record_receipt(receipt, command=f"setup:{action.step_id}")` only when `not action.local_state and not self.writer.has_commit_callback`. Local-state writes and `external_write` actions are excluded from project undo. `[Intent]` `[Tested: test_all_seven_core_parts_work_together_in_isolated_worktree]`
- **Ruled out:** Unconditionally recording receipts in `_apply_action()` (duplicates entries whenever `writer` has a commit callback), or mutating a caller-supplied `SafeFileWriter`'s commit callback inside `SetupEngine.__init__()`.
- **Evidence:** `test_all_seven_core_parts_work_together_in_isolated_worktree` wires `writer.set_commit_callback(...)` to `undo.record_receipt(...)`, applies 3 setup actions, and confirms `undo.apply_undo(undo.plan_undo(), confirmed=True)` removes `sk8r.toml` while leaving `README.md` intact. `[Tested: test_all_seven_core_parts_work_together_in_isolated_worktree]`
- **Limits & failure modes:**
  - Checking `self.writer.has_commit_callback` assumes any attached commit callback records receipts in `UndoStore`; if a callback does something else, setup writes will not be recorded in `self.undo`. `[Untested]`
  - `ensure_dir` uses `SafeFileWriter.ensure_dir()` under the existing setup write lock. A newly created project directory is recorded once, either through the writer’s commit callback or through setup’s fallback receipt recording. `[Tested: test_doctor_respects_local_mode_config_and_setup_ensure_dir_records_undo]`

### SETUP-D7: A saved local setup wins until project setup switches it off

- **Where:** `local.py` (`has_saved_local_setup`, `plan_local_switch_off`), `core.py` (`plan_core_setup_actions`).
- **Problem:** After `setup --mode local`, a `log append` without `--local` wrote into the project.
- **Chosen design:** A `sk8r.toml` in the state folder means local setup, unless its `[project] mode` is `project`. It wins over a committed `sk8r.toml`, so a team can share its policy while someone keeps their own notes private. `setup --mode project` adds a last step, `core.local_off`, which changes that saved mode and appears in the preview. It runs last so that an interrupted setup stays private. An unreadable saved file raises an error instead of falling back to project files. `[Intent]` `[Tested: test_saved_local_setup_wins_until_project_setup_switches_it_off]` `[Tested: test_local_setup_beside_a_shared_policy_leaks_nothing]`
- **Ruled out:** Deleting the saved file, which would lose its settings and isn't undoable.
- **Limits & failure modes:** A saved setup in a custom folder is only found when the same `--state-dir` is passed. `Project` itself doesn't look for it: callers outside the CLI choose `local_mode` themselves.

### SETUP-D8: Show the contents of every file that would be shared

- **Where:** `models.py` (`SetupPlan.shared_files`, `SharedFile`), `validate.py` (`classify_action`).
- **Problem:** The preview named the project files but not their contents, so a team policy could be shared unread.
- **Chosen design:** `shared_files()` lists each planned or matching file in the project folder with its exact bytes. `content` is `None` when the file on disk differs from what setup knows, such as an edited `TODO.md`; the caller must then point to the file. Local and external files aren't included. `[Intent]` `[Tested: test_setup_plan_shows_exact_contents_of_shared_files]`
- **Limits & failure modes:** The approval digest covers planned changes only. It doesn't cover files that setup leaves alone.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `plan_core_setup_actions` | Preserves existing `project.name` and `project.kind` when `ctx.project_name` / `ctx.project_kind` are `None` (defaulting to `"project"` / `"code"` only when unset), and checks `TODO.md` / `log.md` with `.exists()` only | Keeps reruns for guard or mode changes from clobbering existing project metadata or hand-edited `TODO.md` / `log.md` files |
| Q2 | `SetupEngine.plan_setup` | Special-cases `step.step_id == "core.setup" and step.owner == "core"` to pass `eff_user_path` and `eff_user_data`, bypassing the lambda stored in `self._steps[0].plan_fn` | Allows per-call `user_defaults_path` / `user_data` overrides in `plan_setup()` without storing personal settings paths on `SetupContext` |
| Q3 | `classify_action` | Sets `already_done=True` when an existing `write_file` or `external_write` target already has the exact same SHA-256 hash, and drops the content of a skipped action that differs from the file on disk | Makes repeated setup runs idempotent, and keeps a template from being shown as the contents of a file you have edited (`SETUP-D8`) |
| Q4 | `verify_plan_binding` | Recomputes `expected_state` with `local_mode=(plan.context.mode == "local")` alongside checking `project_root` and `plan_digest` | Ensures a plan created for a different project, state directory, or altered action list is rejected even though `self.state_dir` was resolved with `local_mode=False` in `__init__()` |
| Q5 | `verify_no_drift` | Treats `ensure_dir` as drifted if `target.exists()` is `True`, whereas `write_file` and `external_write` require `current.matches_exact(action.before_snapshot)` including SHA-256 | Catches both an unexpected file/directory appearing before `mkdir(exist_ok=False)` and any size, mtime, inode, or content change between preview and apply |
| Q6 | `SetupEngine._apply_action` | Runs `self.writer.ensure_dir(..., lock_held=True)` and uses fallback receipt recording only when the writer has no commit callback | Routes directory creation through the same undo recording as file writes |
| Q7 | `SetupPlan.destination_for` | Builds preview paths with `base.joinpath(*action.relative_path.split("/"))` without calling `resolve_project_path()` | Pure display helper for `preview_lines()`; security validation and symlink refusal run during `classify_action()` via `resolve_action_target()` |
| Q8 | `SetupEngine.apply_setup` | Runs `verify_plan_binding()` before `plan.is_empty` and `dry_run`, and checks `plan.external_paths` before `confirmed` / `confirm_fn` | Rejects mismatched or tampered plans even on dry runs, and fails fast on disallowed external writes before invoking an interactive `confirm_fn` |

## Verification & honest gaps

**Proven in `tests/test_setup_connection.py` and `tests/test_core_e2e.py`:**

- `test_one_go_setup_drift_binding_local_mode_and_external_permission` — unconfirmed apply raises `ConfirmationRequiredError`; cross-engine plan raises `SetupError`; post-plan edit raises `SetupDriftError`; fresh project apply writes 3 files and re-plan is empty; loosening guard choice raises `SafetyLooseningError`; local mode without `.git` or external `state_dir` raises `UnsafePathError`; external writes require `allow_external=True` and leave `local_root` untouched.
- `test_toml_patch_preserves_comments_crlf_and_refuses_unsafe_inline_tables` — updating `sk8r.toml` preserves comments, quoted `#` strings, and `\r\n` endings without `\r\r\n` corruption; inline table edits raise `SetupError` and leave `sk8r.toml` unchanged.
- `test_all_seven_extension_points_and_broken_extension_isolation` — a raising extension `SetupStep` is recorded in `plan.failures` and `CoreConnection.failures()` while healthy extension setup steps still plan and apply.
- `test_all_seven_core_parts_work_together_in_isolated_worktree` — `SetupEngine` integrated with `CoreConnection`, `SafeFileWriter` commit callback, and `UndoStore` applies 3 core files cleanly and supports subsequent undo.

**Remaining untested or best-effort edges:**

- `noop` actions and drift specific to `ensure_dir` targets.
- `apply_setup()` `dry_run=True`, `confirm_fn` returning `False` or `True`, and `SetupPlan.preview_lines()` / `SetupPlan.destination_for()` formatting.
- Tampered `SetupPlan.plan_digest` mismatch on the same `SetupEngine` instance (vs. cross-engine root/state mismatch).
- Invalid `mode`, invalid `guard_choice`, duplicate `register_step()` IDs, malformed `PlannedAction` returned by an extension step (aborting `plan_setup()` outside the planner `try/except`), and `local` mode rejecting a project-scoped extension action in `resolve_action_target()`.
- External symlink leaf rejection (`is_link_or_reparse`), external symlinked ancestor directories (not checked), and partial-apply recovery if a later action fails mid-`apply_setup()`.
- Standalone `SetupEngine` (without a `SafeFileWriter` commit callback) recording setup receipts into `self.undo` via `_apply_action()`.
