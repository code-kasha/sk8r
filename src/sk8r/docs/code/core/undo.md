# Core Undo (`sk8r.core.undo`)

## Summary

`sk8r.core.undo` records committed `SafeFileWriter` changes to an append-only JSONL history, builds a read-only reverse-chronological undo preview, and applies confirmed restorations without clobbering human edits or destroying backups.

It is intentionally **not** a blind rollback mechanism. Every undo step is verified against the current working tree and backup SHA-256 before writing, any edited or damaged path blocks older undo entries for that same path, and backups are always preserved on disk for manual recovery.

**Layout:** Package (`undo/`) split by lifecycle stage — pure dataclasses (`models.py`), checksum/backup verification (`verify.py`), dual-file JSONL history (`history.py`), combining both copies after damage (`combine.py`), unrecorded-mutation recovery markers (`recovery.py`) and their reviewed clearing (`resolve.py`), comparison across changed line endings (`line_endings.py`), read-only preview (`plan.py`), low-level TOCTOU-checked restore primitives (`restore.py`), single-record dispatch (`apply.py`), and the `UndoStore` facade (`store.py`).

## Minimal runnable example

Run with `sk8r` installed (or `src` on `PYTHONPATH`) (uses a temporary folder only):

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.core.safewrite import SafeFileWriter
from sk8r.core.undo import UndoStore

with TemporaryDirectory() as folder:
    root = Path(folder) / "day-trip"
    root.mkdir()
    state = Path(folder) / "state"
    trip, note = root / "trip.txt", root / "museum.txt"
    trip.write_text("Saturday", encoding="utf-8")
    note.write_text("Check hours", encoding="utf-8")
    writer = SafeFileWriter(root, state_dir=state)
    undo = UndoStore(root, state_dir=state, writer=writer)
    writer.set_commit_callback(undo.record_receipt)
    writer.write_text("trip.txt", "Sunday")
    writer.write_text("museum.txt", "Closed Saturday")
    trip.write_text("Sunday, 09:15 train", encoding="utf-8")

    plan = undo.plan_undo()
    assert len(plan.items) == 2 and plan.actionable_count == 1
    for item in plan.items:
        print(item.record.relative_path, "restore" if item.will_undo else "leave")
    assert undo.apply_undo(plan, confirm_fn=lambda _: False).cancelled
    assert note.read_text(encoding="utf-8") == "Closed Saturday"

    # Simulate approval for this temporary example only.
    result = undo.apply_undo(plan, confirm_fn=lambda _: True)
    assert (result.undone_count, result.left_count) == (1, 1)
    assert note.read_text(encoding="utf-8") == "Check hours"
    assert trip.read_text(encoding="utf-8") == "Sunday, 09:15 train"
```

## Reading order & file guide

Read the twelve implementation files in this order:

1. `models.py` — `VALID_UNDO_KINDS`, `is_valid_sha256()`, and frozen dataclasses (`UndoRecord`, `DamagedRecord`, `UndoPlanItem`, `UndoPlan`, `UndoOutcome`, `UndoResult`). Pure data shapes; no I/O.
2. `verify.py` — `sha256_prefix()`, `read_slice()`, `safe_backup_path()`, `verify_backup()`, and `validate_committed_integrity()`. Enforces backup path containment and SHA-256 integrity (`UNDO-D5`, `UNDO-D7`).
3. `history.py` — `parse_history_line()`, `append_history_jsonl()`, `load_entries_from()`, and `load_active_history()`. Append-only dual-file JSONL persistence with reversal tombstones and conservative `history.last_good.jsonl` fallback (`UNDO-D2`, `Q1`, `Q2`).
4. `index.py` — `HistoryIdIndex`, in-memory set of committed change IDs, checked by hash against the file on every use, over `history.jsonl` (`UNDO-D2`, `Q3`).
5. `recovery.py` — `RecoveryMarker`, `write_recovery_marker()`, `load_recovery_markers()`, and `clear_recovery_marker()` (`UNDO-D2`).
6. `resolve.py` *(deletes markers)* — `validate_record_id()`, `recovery_digest()`, and `resolve_recovery_markers()`. Never clear a marker the caller hasn't named or previewed (`UNDO-D2`).
7. `line_endings.py` — recognises a file whose only change is its line endings, so undo still works after Git converted them.
8. `combine.py` — `combine_in_order()` and `merge_repeats()`. Rebuilds one history from both copies after damage (`UNDO-D2`, `UNDO-D9`).
9. `plan.py` *(high-stakes read-only preview)* — `inspect_undo_record()` and `build_undo_plan()`.
   - **Invariants:** Strictly read-only; simulates reverse-chronological `VirtualState` and `scheduled_removals`, and propagates any damaged or failed path into `blocked_paths` so older records on that path never undo (`UNDO-D3`, `Q4`, `Q5`).
   - **Safe edit boundaries:** Improving human-readable skip reasons is safe; never mutate disk or bypass `blocked_paths`.
   - **Verify:** `test_user_edited_file_blocks_overlapping_older_changes_and_keeps_backup`, `test_planned_entries_skipped_and_damaged_history_protects_affected_path`.
10. `restore.py` *(high-stakes mutation primitives)* — `fail_outcome()`, `atomic_restore_bytes()`, `apply_created_undo()`, and `apply_bounded_append_undo()`.
   - **Invariants:** Every restore re-checks links and exact snapshots (or bounded-append tail hash) after staging/`before_replace_hook` before `os.replace()`/`unlink()`/`truncate()`, clears read-only right before mutation, and cleans up `.sk8r-undo-*` temp files on failure (`UNDO-D6`, `UNDO-D7`, `Q7`, `Q8`).
   - **Safe edit boundaries:** Tuning error wording is safe; never skip the post-hook re-check or delete backups.
   - **Verify:** `test_corrupted_backup_and_concurrent_edit_during_restore_are_safe`, `test_confirmation_required_and_chained_create_modify_append_undo_cleanly`.
11. `apply.py` *(high-stakes mutation dispatcher)* — `apply_single_record()`, validating paths, `blocked_paths`, committed integrity, and backup hashes before dispatching to `restore.py` (`UNDO-D5`, `UNDO-D6`, `Q6`).
   - **Verify:** `test_confirmation_required_and_chained_create_modify_append_undo_cleanly`, `test_corrupted_backup_and_concurrent_edit_during_restore_are_safe`.
12. `store.py` — `UndoStore`, the public facade managing receipt recording, confirmation gating, workspace `"write"` locking, and reversal tombstones (`UNDO-D4`, `Q3`, `Q9`).

External callers import the public API (`UndoStore`, `UndoRecord`, `DamagedRecord`, `UndoPlanItem`, `UndoPlan`, `UndoOutcome`, `UndoResult`) from `sk8r.core.undo` (`__init__.py`).

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `VALID_UNDO_KINDS` | `models.py` | UNDO-D1, UNDO-D2 |
| `is_valid_sha256` | `models.py` | UNDO-D5 |
| `UndoRecord` | `models.py` | UNDO-D1, UNDO-D7 |
| `UndoRecord.is_bounded_append` | `models.py` | UNDO-D7 |
| `DamagedRecord` | `models.py` | UNDO-D1, UNDO-D2, Q1 |
| `UndoPlanItem` | `models.py` | UNDO-D1, UNDO-D3, UNDO-D5 |
| `UndoPlan` | `models.py` | UNDO-D1, UNDO-D3, UNDO-D4 |
| `UndoOutcome` | `models.py` | UNDO-D1, UNDO-D5, UNDO-D6 |
| `UndoResult` | `models.py` | UNDO-D1, UNDO-D4 |
| `sha256_prefix` | `verify.py` | UNDO-D7, Q4 |
| `read_slice` | `verify.py` | UNDO-D7, Q8 |
| `safe_backup_path` | `verify.py` | UNDO-D5 |
| `verify_backup` | `verify.py` | UNDO-D5 |
| `validate_committed_integrity` | `verify.py` | UNDO-D2, UNDO-D7 |
| `path_key` | `combine.py` | UNDO-D2 |
| `combine_in_order` | `combine.py` | UNDO-D2 |
| `merge_repeats` | `combine.py` | UNDO-D9 |
| `history_digest` | `history.py` | UNDO-D2, UNDO-D4 |
| `parse_history_line` | `history.py` | UNDO-D2, Q1 |
| `preflight_history_writable` | `history.py` | UNDO-D2 |
| `append_history_files` | `history.py` | UNDO-D2 |
| `append_history_jsonl` | `history.py` | UNDO-D2 |
| `load_recorded_change_ids` | `history.py` | UNDO-D2, Q3 |
| `load_entries_from` | `history.py` | UNDO-D2 |
| `load_active_history` | `history.py` | UNDO-D2, Q2 |
| `RECOVERY_PREFIX` | `recovery.py` | UNDO-D2 |
| `RECOVERY_SUFFIX` | `recovery.py` | UNDO-D2 |
| `MARKER_TYPE` | `recovery.py` | UNDO-D2 |
| `RecoveryMarker` | `recovery.py` | UNDO-D2 |
| `build_post_commit_undo_error` | `recovery.py` | UNDO-D2 |
| `VALID_RECORD_ID_RE` | `recovery.py` | UNDO-D2 |
| `validate_record_id` | `resolve.py` | UNDO-D2 |
| `recovery_digest` | `resolve.py` | UNDO-D2 |
| `resolve_recovery_markers` | `resolve.py` | UNDO-D2 |
| `HistoryIdIndex` | `index.py` | UNDO-D2, Q3 |
| `HistoryIdIndex.sync` | `index.py` | UNDO-D2, Q3 |
| `write_recovery_marker` | `recovery.py` | UNDO-D2 |
| `clear_recovery_marker` | `recovery.py` | UNDO-D2 |
| `load_recovery_markers` | `recovery.py` | UNDO-D2, UNDO-D3 |
| `other_line_endings` | `line_endings.py` | UNDO-D8 |
| `matches_except_line_endings` | `line_endings.py` | UNDO-D8 |
| `file_matches` | `line_endings.py` | UNDO-D8 |
| `find_append` | `line_endings.py` | UNDO-D8 |
| `inspect_undo_record` | `plan.py` | UNDO-D3, UNDO-D5, UNDO-D7, Q5 |
| `build_undo_plan` | `plan.py` | UNDO-D1, UNDO-D3 |
| `_current_hash_state` | `plan.py` | UNDO-D3, UNDO-D7, Q4 |
| `_inspect_bounded_append` | `plan.py` | UNDO-D3, UNDO-D7 |
| `latest_change` | `plan.py` | UNDO-D9 |
| `fail_outcome` | `restore.py` | UNDO-D6 |
| `keep_copy` | `restore.py` | UNDO-D9 |
| `find_tail_to_remove` | `restore.py` | UNDO-D7, UNDO-D9 |
| `atomic_restore_bytes` | `restore.py` | UNDO-D6, Q7 |
| `apply_created_undo` | `restore.py` | UNDO-D6 |
| `apply_bounded_append_undo` | `restore.py` | UNDO-D6, UNDO-D7, Q8 |
| `apply_single_record` | `apply.py` | UNDO-D1, UNDO-D5, UNDO-D6, Q6 |
| `UndoStore` | `store.py` | UNDO-D1, UNDO-D2, UNDO-D4 |
| `UndoStore.set_before_replace_hook` | `store.py` | UNDO-D6, Q7 |
| `UndoStore.preflight_record` | `store.py` | UNDO-D2 |
| `UndoStore.record_receipt` | `store.py` | UNDO-D2, Q3 |
| `UndoStore.record_planned` | `store.py` | UNDO-D2 |
| `UndoStore.load_active_records` | `store.py` | UNDO-D2, Q2 |
| `UndoStore.list_recovery_markers` | `store.py` | UNDO-D2 |
| `UndoStore.resolve_recovery_markers` | `store.py` | UNDO-D2 |
| `UndoStore.plan_undo` | `store.py` | UNDO-D3, UNDO-D4, UNDO-D9 |
| `UndoStore.apply_undo` | `store.py` | UNDO-D3, UNDO-D4, UNDO-D6, Q9 |

## Conscious decisions

### UNDO-D1: Files split by lifecycle stage instead of a single store module

- **Where:** all files of the package, as listed under **Layout** at the top.
- **Problem:** Placing JSONL parsing, read-only preview simulation, destructive file restoration, and durable history orchestration in one file blurs the boundary between preview inspection and disk mutation and pushes past the repository file-size ceiling.
- **Chosen design:** Separate immutable data shapes (`models.py`), checksum/backup verification (`verify.py`), dual-file JSONL history (`history.py`), read-only reverse-chronological planning (`plan.py`), low-level restore primitives (`restore.py`), single-record dispatch (`apply.py`), and the `UndoStore` facade (`store.py`), with `__init__.py` re-exporting `UndoStore` and the six public dataclasses. `[Intent]`
- **Ruled out:** Folding planning and restoration helpers directly into `UndoStore`: keeping `plan.py` structurally separate from `apply.py` makes it straightforward to audit that previewing never mutates the project tree.
- **Limits & failure modes:** Any new change `kind` or verification rule must stay synchronized across `models.py` (`VALID_UNDO_KINDS`), `verify.py` (`validate_committed_integrity`), `plan.py` (`inspect_undo_record`), and `apply.py` (`apply_single_record`).

### UNDO-D2: Append-only dual-file JSONL history with reversal tombstones and conservative fallback

- **Where:** `history.py` (`append_history_jsonl`, `load_entries_from`, `load_active_history`, `parse_history_line`), `verify.py` (`validate_committed_integrity`), `store.py` (`UndoStore.load_active_records`, `UndoStore.record_receipt`, `UndoStore.record_planned`).
- **Problem:** Rewriting a history file in place on every write or undo risks corrupting prior entries on an interrupted write, while silently skipping malformed lines could allow an unsafe undo of a file whose history is partially damaged.
- **Chosen design:**
  - `append_history_jsonl()` serializes each record as compact UTF-8 JSON (`separators=(",", ":")`, `sort_keys=True`), ensures a leading newline if an existing history file does not end with `\n`, and appends with `flush()` + `os.fsync()` to both `undo/history.jsonl` and `undo/history.last_good.jsonl`. Any `OSError` raises `UndoError` (`core.20k`).
  - `record_receipt()` ignores `local_only=True` receipts, uncommitted receipts (`committed=False`), and duplicate `record_id`s already recorded in `history.jsonl` (looked up via `HistoryIdIndex`). `record_planned()` writes a `committed=False` entry which `load_active_records()` skips so planned-but-unwritten records are never undone.
  - Undoing a record appends a `{"type": "reversed", "reverses": <record_id>, "reversed_at_ns": ...}` tombstone rather than editing previous lines; `load_active_records()` filters out uncommitted and reversed entries and reverses the active list to newest-first order.
  - `parse_history_line()` validates JSON structure, field types (guarding `isinstance(kind, str)` before `VALID_UNDO_KINDS` membership and rejecting `bool` for integer fields), and `validate_committed_integrity()`, returning a `DamagedRecord` (recording `relative_path` when extractable) rather than aborting the load. `[Tested: test_undo_create_append_modify_chain_binding_and_non_string_kind]`
  - When `history.jsonl` has a `DamagedRecord`, `load_active_records()` also reads `history.last_good.jsonl`. It adds the changes and reversals that `history.jsonl` lacks, in their original order. Steps that only one file has are placed by `sequence_ns`. `[Tested: test_step_missing_from_the_second_copy_keeps_its_place]` The damage is still reported. A path named by a damaged line stays blocked however it's written, and nothing is added for it. `[Tested: test_damaged_line_blocks_its_file_however_the_path_is_written]` `[Tested: test_damaged_history_keeps_older_steps_after_the_next_save]` `[Tested: test_damaged_line_in_the_middle_keeps_the_order_and_undone_steps]` `[Tested: test_planned_entries_skipped_and_damaged_history_protects_affected_path]`
- **Ruled out:**
  - Editing or truncating `history.jsonl` in place on undo: loses audit trail and increases corruption exposure on crash.
  - Using `history.last_good.jsonl` only when `history.jsonl` has no valid record left: the next save adds one, and the older steps then disappear from the list. A damaged reversal would also offer a step again that was already undone.
  - Replacing `history.jsonl` with the copy: that could clear the damage signal which blocks older records on a damaged path.
- **Evidence:** `test_planned_entries_skipped_and_damaged_history_protects_affected_path` records an uncommitted planned entry for `untouched.txt`, injects both an unparseable JSON line and a committed record missing `after_sha256` for `edited.txt`, and confirms `untouched.txt` is skipped, `edited.txt` is reported as damaged and left untouched, and `ok.txt` still undoes cleanly. `[Tested: test_planned_entries_skipped_and_damaged_history_protects_affected_path]`
- **Limits & failure modes:**
  - `UndoStore.preflight_record()` validates private-state paths and writability before mutation so unwritable undo state fails with `committed=False` before touching the target. If post-commit recording still fails, `append_history_files()` and `build_post_commit_undo_error()` distinguish primary-history failure (`status="unrecorded"`, writing a best-effort `recovery-<record_id>.json` marker in `unfinished/` when writable) from secondary `history.last_good.jsonl` failure (`status="incomplete_redundancy"`), without misrepresenting backup availability for `created`, `dir_created`, or `appended` receipts. `record_receipt()` deduplicates against persisted `history.jsonl` via `HistoryIdIndex`, and unresolved recovery markers block undo traversal for affected paths and are surfaced by `Doctor`. `[Tested: test_undo_preflight_and_post_commit_primary_secondary_and_marker_failures]` `[Tested: test_duplicate_receipt_dedup_and_undo_blocks_across_unresolved_recovery]`
  - Preflight plus post-commit recovery markers is not a crash-atomic transaction: hard process termination between `os.replace()` and `record_receipt()` can still leave an unrecorded mutation. Unresolved recovery markers can be previewed and cleared after verification via `UndoStore.resolve_recovery_markers()` (`sk8r undo resolve --id <record_id> --yes`, or `--all --yes --expect-digest <digest>` with the digest from `--dry-run`). The digest is checked under the write lock, so a marker added or changed since the preview stops the whole clear. It covers each marker's full contents, which are compared again just before deletion. A program that ignores the write lock could still replace a marker between that comparison and the deletion. `[Tested: test_resolve_all_clears_only_the_previewed_markers]` `[Tested: test_changed_marker_is_never_cleared]` Corrupt markers without a valid matching `record_id` are reported in `damaged` and `Doctor` for manual inspection without blocking unrelated paths.
  - `HistoryIdIndex.sync()` reads the whole file each time and compares a SHA-256 of the part it already parsed. If that part is unchanged it parses only the new lines; otherwise it parses everything again. A read error raises `UndoError`: resolve then clears nothing, listing shows every marker, and `record_receipt()` neither appends nor clears, but writes a recovery marker and raises. A marker already saved for that ID is kept, and counts as saved only if it describes the same change; otherwise the error names it in `recovery_conflict`. The marker stays hidden once a readable history contains its ID. `[Tested: test_index_notices_edited_history_and_never_hides_markers_on_read_errors]` `[Tested: test_unreadable_history_keeps_the_marker_and_never_records_twice]` `[Tested: test_deeply_nested_history_and_edits_during_append_are_noticed]`
  - History and marker reads go through `read_regular_bytes()`, which refuses pipes, folders and devices without waiting on them. Appending to history checks the same things on the file it opened. `[Tested: test_named_pipe_as_history_does_not_hang]`
  - History files grow monotonically; `UndoStore` performs no compaction or pruning.

### UNDO-D3: Reverse-chronological virtual state simulation and per-path failure blocking

- **Where:** `plan.py` (`build_undo_plan`, `inspect_undo_record`, `_current_hash_state`, `_inspect_bounded_append`), `store.py` (`UndoStore.apply_undo`).
- **Problem:** A single file often accumulates multiple `sk8r` edits (for example, directory creation, file creation, modification, then append). Checking every record directly against current disk bytes would wrongly flag older records as modified, while undoing an older record on a path after a newer record failed would overwrite user edits.
- **Chosen design:**
  - `build_undo_plan()` inspects active records newest-first while maintaining `damaged_paths`, `blocked_paths` (seeded with `damaged_paths`), `scheduled_removals`, and `virtual_state: dict[str, tuple[bool, str | None, int | None]]` mapping each normalized relative path to `(exists, expected_sha256, expected_truncated_size)`.
  - Each record that passes validation updates `virtual_state` to the expected post-undo state (`(False, None, None)` for `created`, `(True, rec.before_sha256, None)` for `modified`/`appended`/`deleted`, `(True, None, rec.append_offset)` for bounded appends) and records removed paths in `scheduled_removals` so an enclosing `dir_created` can verify that all current children are already scheduled for removal.
  - Any failure in `inspect_undo_record()` adds `clean_rel` to `blocked_paths`, causing every older record for that path to plan as `will_undo=False` with `"a newer change to it couldn't be undone"`. `apply_undo()` enforces the same `blocked_paths` propagation dynamically if a step fails at apply time. `[Intent]` `[Tested: test_confirmation_required_and_chained_create_modify_append_undo_cleanly]` `[Tested: test_user_edited_file_blocks_overlapping_older_changes_and_keeps_backup]`
- **Ruled out:**
  - Evaluating each record independently against on-disk state: cannot preview chained changes on the same file or newly created parent directories.
  - Continuing to undo older entries on a path after a newer entry was blocked: would revert past an un-reverted human edit.
- **Evidence:** `test_confirmation_required_and_chained_create_modify_append_undo_cleanly` chains `ensure_dir` -> create -> modify -> append on `gen/chain.txt` and proves all 4 items plan as actionable and undo cleanly including removing `gen/`. `test_user_edited_file_blocks_overlapping_older_changes_and_keeps_backup` edits `doc.txt` after two `sk8r` writes and proves both records become `will_undo=False` with the older record blocked by `"newer change"`. `[Tested: test_confirmation_required_and_chained_create_modify_append_undo_cleanly]` `[Tested: test_user_edited_file_blocks_overlapping_older_changes_and_keeps_backup]`
- **Limits & failure modes:**
  - `dir_created` checks for current children that will remain and for descendants that a newer undo record would restore into the directory. In either case, the preview keeps the directory, matching the restore-time requirement that it be empty. `[Tested: test_undo_plan_blocks_dir_created_when_newer_deleted_child_restores]`
  - In `apply_undo()`, `blocked_paths` is seeded with raw `d.relative_path` rather than normalizing via `validate_relative_path()` (unlike `build_undo_plan()`), so passing a hand-constructed `UndoPlan` whose `DamagedRecord.relative_path` is non-normalized would not match `clean_rel` inside `apply_single_record()`. `[Untested]`

### UNDO-D4: Mandatory confirmation gate and workspace write lock before mutating files

- **Where:** `store.py` (`UndoStore.plan_undo`, `UndoStore.apply_undo`).
- **Problem:** Undo modifies, truncates, or deletes files in the user's project. Executing undo without explicit approval or without serializing against `SafeFileWriter` can surprise the user or race with another `sk8r` write.
- **Chosen design:**
  - `plan_undo()` is strictly read-only and binds `UndoPlan` to `(project_root, state_dir, history_digest)` via `history_digest()`. Calling `apply_undo()` validates the plan's `project_root` and `state_dir` binding up front (raising `UndoError`, `core.20k`), then enforces confirmation (`ConfirmationRequiredError`, `core.08b`, or `cancelled=True` when `confirm_fn` returns falsy).
  - Confirmed mutations run inside `with self.writer.lock("write"):`, revalidating `history_digest()` under the lock (raising `UndoError`, `core.20k`, if undo history changed after preview) before applying each record. `[Intent]` `[Tested: test_confirmation_required_and_chained_create_modify_append_undo_cleanly]` `[Tested: test_undo_create_append_modify_chain_binding_and_non_string_kind]` `[Tested: test_all_seven_core_parts_work_together_in_isolated_worktree]`
- **Ruled out:**
  - Applying undo without an explicit confirmation signal: violates the preview-and-confirm safety boundary.
  - Running undo outside `self.writer.lock("write")`: allows concurrent `SafeFileWriter` operations to interleave with restores and history appends.
- **Evidence:** `test_confirmation_required_and_chained_create_modify_append_undo_cleanly` verifies `apply_undo(plan)` raises `ConfirmationRequiredError`, `confirm_fn=lambda _: False` returns `cancelled=True`, and `confirm_fn=lambda _: True` applies all 4 changes; `test_all_seven_core_parts_work_together_in_isolated_worktree` verifies `apply_undo(..., confirmed=True)` inside a linked worktree. `[Tested: test_confirmation_required_and_chained_create_modify_append_undo_cleanly]` `[Tested: test_all_seven_core_parts_work_together_in_isolated_worktree]`
- **Limits & failure modes:**
  - The workspace lock covers only the apply loop, not the interval between `plan_undo()` and `apply_undo()`; concurrent changes during confirmation are caught per-file by re-verification in `apply_single_record()`.
  - `dry_run=True` returns before checking `confirmed` or `confirm_fn`, emitting `reason=i.reason or "dry run"` on every outcome. `[Tested: test_undo_last_good_fallback_dedup_and_dry_run_order]`

### UNDO-D5: Backup path containment, SHA-256 verification, and non-destructive retention

- **Where:** `models.py` (`is_valid_sha256`), `verify.py` (`safe_backup_path`, `verify_backup`), `plan.py` (`inspect_undo_record`), `apply.py` (`apply_single_record`).
- **Problem:** A tampered history entry could point `backup_name` outside `backups_dir` (via traversal or symlinks), or a backup file on disk could be missing or corrupted. Deleting backups during undo or on conflict would destroy the user's recovery copy.
- **Chosen design:**
  - `safe_backup_path()` rejects empty names and any name containing `/`, `\`, `..`, or `\x00`, then resolves `(backups_dir / backup_name)` and verifies `.relative_to(backups_dir.resolve(strict=False))`.
  - `verify_backup()` validates `expected_sha256` against `^[0-9a-f]{64}$`, rejects missing files and symlinks/reparse points (`is_link_or_reparse`), reads the bytes, and verifies `sha256_bytes(data) == expected_sha256`.
  - Neither planning nor applying deletes backup files; `UndoPlanItem.backup_path` and `UndoOutcome.backup_path` expose the backup location even when an item is skipped. `[Intent]` `[Tested: test_user_edited_file_blocks_overlapping_older_changes_and_keeps_backup]` `[Tested: test_corrupted_backup_and_concurrent_edit_during_restore_are_safe]`
- **Ruled out:**
  - Restoring directly from a backup filename without containment or digest checks: risks reading arbitrary paths or restoring corrupted content.
  - Removing backup files after undo or on mismatch: prevents manual inspection and recovery when a file has diverged.
- **Evidence:** `test_corrupted_backup_and_concurrent_edit_during_restore_are_safe` tampers with `cfg.toml`'s backup and confirms `plan_undo()` marks it `will_undo=False`, while both that test and `test_user_edited_file_blocks_overlapping_older_changes_and_keeps_backup` confirm intact backups remain on disk. `[Tested: test_corrupted_backup_and_concurrent_edit_during_restore_are_safe]` `[Tested: test_user_edited_file_blocks_overlapping_older_changes_and_keeps_backup]`
- **Limits & failure modes:**
  - `verify_backup()` loads the entire backup file into memory (`read_bytes()`), and `apply_single_record()` verifies the backup again at apply time rather than trusting the plan.
  - `UndoStore` never prunes old backups from `backups_dir`.

### UNDO-D6: Re-verification, staged atomic replacement, symlink refusal, and read-only clearing on apply

- **Where:** `restore.py` (`atomic_restore_bytes`, `apply_created_undo`, `apply_bounded_append_undo`), `apply.py` (`apply_single_record`), `store.py` (`UndoStore.set_before_replace_hook`).
- **Problem:** Between preview and apply — or while staging restore bytes — another process or the user can edit the target file, replace a path component with a symlink/reparse point, or mark the file read-only. Direct overwrites risk partial files or clobbering concurrent edits.
- **Chosen design:**
  - `apply_single_record()` re-validates `relative_path` (`allow_git_dir=False`), committed integrity, and `resolve_project_path(..., allow_git_dir=False, check_target_symlink=True)` before touching the target.
  - `atomic_restore_bytes()` creates sibling staging files exclusively with `os.open(..., os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)` and a random suffix (`.sk8r-undo-<record_id>-<hex>.tmp`), flushes and `os.fsync()`s the bytes, invokes optional `before_replace_hook`, re-checks `assert_no_links_within(..., check_target=True)` and `snapshot_file(target, include_hash=True).matches_exact(expected_snapshot)`, preserves existing POSIX file mode when overwriting, calls `clear_readonly(target)` if present, and swaps via `os.replace(stage, target)`. Deleted-file restores recreate missing parents via `ensure_parents_safe()`. On any mismatch, `Sk8rError`, or `OSError`, the staging file is unlinked (`missing_ok=True`).
  - `apply_created_undo()` follows the same verify -> hook -> re-check (`matches_exact`) -> `clear_readonly` -> `unlink()` sequence; `dir_created` rejects symlinks/reparse points, non-directories, and non-empty directories before `target.rmdir()`. `[Intent]` `[Tested: test_corrupted_backup_and_concurrent_edit_during_restore_are_safe]` `[Tested: test_confirmation_required_and_chained_create_modify_append_undo_cleanly]`
- **Ruled out:**
  - Overwriting the target in place without a sibling staging file or post-stage re-check: leaves partial files on failure and clobbers edits made while staging.
  - Refusing read-only targets: clearing the read-only bit right before verified `os.replace`/`unlink`/`truncate` lets undo handle read-only project files cleanly.
- **Evidence:** `test_corrupted_backup_and_concurrent_edit_during_restore_are_safe` uses `set_before_replace_hook` to overwrite `schedule.txt` with `"Monday\n"` after staging and proves undo aborts (`undone_count == 0`), `"Monday\n"` survives, the `"Saturday\n"` backup stays intact, and no `.sk8r-undo-*` temp files remain. `test_confirmation_required_and_chained_create_modify_append_undo_cleanly` marks `gen/chain.txt` read-only (`stat.S_IREAD`) and proves undo succeeds. `[Tested: test_corrupted_backup_and_concurrent_edit_during_restore_are_safe]` `[Tested: test_confirmation_required_and_chained_create_modify_append_undo_cleanly]`
- **Limits & failure modes:**
  - Re-checking right before `os.replace()`/`unlink()`/`truncate()` narrows rather than eliminates the OS-level TOCTOU window between `snapshot_file()` and the final filesystem call. `[OS behavior]`
  - `atomic_restore_bytes()` calls `os.fsync()` on the staging file but does not `fsync` the parent directory. `[Untested]`
  - For `deleted` records, `target.parent.mkdir(parents=True, exist_ok=True)` runs before `atomic_restore_bytes()`; if a later check fails, any newly created empty parent directories remain. `[Untested]`
  - For `dir_created`, `before_replace_hook` is not called and `assert_no_links_within` is not re-run after `resolve_project_path()`. `[Untested]`

### UNDO-D7: Bounded-append undo via tail-slice checksum verification and in-place truncation

- **Where:** `models.py` (`UndoRecord.is_bounded_append`), `verify.py` (`read_slice`, `sha256_prefix`, `validate_committed_integrity`), `plan.py` (`_inspect_bounded_append`, `_current_hash_state`), `restore.py` (`apply_bounded_append_undo`).
- **Problem:** Append-only files (such as `log.md`) are appended by `SafeFileWriter` with a chunk backup and `(append_offset, append_length, append_sha256)` rather than full-file SHA-256 digests and full-file backups. Requiring full-file backups and rewrites for every append scales poorly with log size.
- **Chosen design:**
  - When `kind == "appended"` and `append_offset >= 0`, `append_length > 0`, and a valid 64-hex `append_sha256` are present (`UndoRecord.is_bounded_append`), `validate_committed_integrity()` validates offset/length instead of requiring `before_sha256`, `after_sha256`, and a full-file backup.
  - During planning, `_inspect_bounded_append()` checks that current (or virtual) file size equals `append_offset + append_length` and that `sha256_bytes(read_slice(target, append_offset, append_length)) == append_sha256`, then stores `(True, None, rec.append_offset)` in `virtual_state`. If an older record on the same file needs a full-file digest, `_current_hash_state()` computes `sha256_prefix(target, virt_size)` over only the prefix that will remain after truncation.
  - During apply, `apply_bounded_append_undo()` verifies size, metadata, and tail slice SHA-256 before and after `before_replace_hook`, clears read-only, and truncates in place via `target.open("r+b")` -> `handle.truncate(rec.append_offset)` -> `flush()` -> `os.fsync()`. `[Intent]` `[Tested: test_confirmation_required_and_chained_create_modify_append_undo_cleanly]`
- **Ruled out:**
  - Requiring a full-file backup and full-file rewrite for every append: adds O(file size) I/O per log entry even when only the appended slice needs removal.
  - Truncating solely on file size without checking `append_sha256`: could discard an equal-length human edit at the end of the file.
- **Evidence:** `test_confirmation_required_and_chained_create_modify_append_undo_cleanly` appends `b"v3\n"` to `gen/chain.txt` after `ensure_dir`, create, and modify, confirming bounded-append planning (including `sha256_prefix()` for the preceding modify/create steps) and read-only in-place truncation undo cleanly. `[Tested: test_confirmation_required_and_chained_create_modify_append_undo_cleanly]`
- **Limits & failure modes:**
  - Bounded-append undo checks file size, metadata, and the appended slice `[append_offset : append_offset + append_length]`, **not** bytes before `append_offset`; an external equal-size in-place edit to the prefix goes undetected by a standalone bounded-append undo (though an older `modified`/`created` record in the same plan hashes the prefix via `sha256_prefix()`). `[Untested]`
  - Unlike backup restores, `apply_bounded_append_undo()` truncates the target file in place (`r+b` + `truncate`) rather than staging a temp copy and calling `os.replace()`.
  - Neither `_inspect_bounded_append()` nor `apply_bounded_append_undo()` catches `OSError` around `read_slice(target, ...)`; an unreadable file during slice reading propagates `OSError` instead of returning a soft plan/outcome failure. `[Untested]`

### UNDO-D8: A change of line endings alone doesn't count as an edit

- **Where:** `line_endings.py`, used by `plan.py`, `apply.py` and `restore.py`.
- **Problem:** Git on Windows often rewrites a file's line endings on checkout (`core.autocrlf`). The checksum then differs although the text is the same, so undo left every such file alone.
- **Chosen design:** When a checksum doesn't match, undo compares once more with the other line endings: CRLF read as LF, or LF read as CRLF. Only a file whose line endings are all the same kind qualifies. A file with mixed endings, a lone `\r` or a NUL byte needs an exact match. A replaced file gets its backup back byte for byte. An undone append cuts the file at the matching place and keeps its current line endings. The checks just before the write still compare exact bytes. `[Tested: test_changed_line_endings_do_not_stop_undo]` `[Tested: test_undo_after_a_line_ending_change_keeps_the_earlier_text]` `[Tested: test_real_edits_still_stop_undo_when_line_endings_changed]` `[Tested: test_edit_during_undo_is_noticed_when_line_endings_changed]`
- **Ruled out:** Asking Git, because undo also works without a repository. Ignoring line endings everywhere, because a mixed file may be a real edit.
- **Limits & failure modes:** If sk8r's own write left mixed line endings and Git then made them uniform, undo leaves the file alone. The second comparison reads the whole file into memory, but only after the first one failed.

### UNDO-D9: The command takes back one change, and undo keeps what it removes

- **Where:** `plan.py` (`latest_change`), `store.py` (`UndoStore.plan_undo`), `restore.py` (`keep_copy`), `cli/commands/undo.py`.
- **Problem:** Up to 0.7.0, `sk8r undo restore --yes` took back the whole history, down to the first setup. That removed the plan, the log and open handoffs, and there was no copy of the removed text. Handoffs aren't in Git, so they were gone.
- **Chosen design:**
  - `sk8r undo preview` and `sk8r undo restore` cover the newest change that can still be undone. Newer changes that can't be undone are listed with the reason. In that case, and when part of the history is damaged, `restore --yes` stops until the reviewed digest is passed with `--expect-digest`, so it never slides to an older, unrelated change by itself. `--all` covers the whole history. Both choices give a different plan digest, so a reviewed preview can't approve the other one.
  - `latest_change()` cuts the finished plan instead of planning less. An item only depends on newer ones, so the checks stay the same.
  - Before undo removes or replaces text, `keep_copy()` checks that it holds the text that undo is about to remove, then saves it as `backups/<record_id>.<start of its SHA-256>.undone` in the state folder and verifies it. If that fails, the change stays. The name depends on the text, so a different copy is never overwritten. An existing copy is reused only if it still has the same text and no other name through a hard link. For an append, the position and the checksum of the removed part come from one read. Each temporary file has its own name, so one that sk8r didn't create stays. `[Tested: test_append_copy_matches_the_tail_that_was_checked]` `[Tested: test_a_hard_linked_copy_is_not_a_copy]` `[Tested: test_repeated_entries_count_once_and_foreign_temporary_files_stay]`
  - Two different changes with one record ID count as damaged, because one reversal would hide both. The same change recorded twice counts once. `[Tested: test_two_changes_with_one_id_count_as_damaged]` The result names the copy. For an append, the copy has only the removed part. `[Intent]` `[Tested: test_latest_only_takes_back_one_change_and_keeps_what_it_removes]` `[Tested: test_nothing_is_undone_when_the_copy_cannot_be_kept]` `[Tested: test_a_file_swapped_during_the_copy_is_never_undone]` `[Tested: test_a_kept_copy_is_never_overwritten]` `[Tested: test_cli_undo_never_slides_to_an_older_change_unreviewed]` `[Tested: test_cli_undo_confirmation_and_plan_digest_pinning]`
- **Ruled out:** Leaving the default and only adding a warning, because an AI may run `--yes` without reading it. Grouping changes by command, because the history doesn't record which changes belong together.
- **Limits & failure modes:** One setup writes several files, so taking back a setup needs several steps or `--all`. In Python, `plan_undo()` still returns the whole history. Pass `latest_only=True` for one change. An edit made after the last check and before the removal isn't in the copy (see `UNDO-D6`). sk8r doesn't put a copy back by itself, and doesn't delete old copies.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `parse_history_line` | Explicitly rejects `bool` for integer fields (`sequence_ns`, `append_offset`, `append_length`) and preserves `relative_path` on `DamagedRecord` when extractable | In Python `isinstance(True, int)` is `True`; preserving `relative_path` lets `build_undo_plan()` block older changes to a file whose history line is damaged |
| Q2 | `UndoStore.load_active_records` | Combines both history files when `history.jsonl` has a damaged entry, and still returns its `damaged` tuple | Recovers steps from damaged lines without hiding the damage or unblocking a damaged path |
| Q3 | `UndoStore.record_receipt` | Returns `None` without writing when `receipt.local_only`, `not receipt.committed`, or `receipt.record_id` is in the IDs from `HistoryIdIndex` | Keeps local-only state writes and failed writes out of project undo history and avoids duplicate lines on the same store instance |
| Q4 | `_current_hash_state` | Computes `sha256_prefix(target, virt_size)` when `virtual_state` holds `(True, None, virt_size)` from a planned bounded append | Lets older `modified` or `created` records in the same chain match `after_sha256` against the post-truncation bytes without modifying disk during preview |
| Q5 | `inspect_undo_record` | Checks `scheduled_removals` for current children and `virtual_state` for descendants that would be restored | Removes a newly created folder only when the preview expects it to be empty at that step |
| Q6 | `apply_single_record` | For `deleted` records, rejects restore if `snap.exists` and calls `target.parent.mkdir(parents=True, exist_ok=True)` before `atomic_restore_bytes()` | Prevents overwriting a newly recreated file at the deleted path, while recreating missing parent folders needed for sibling staging |
| Q7 | `atomic_restore_bytes` | Writes backup bytes to `.sk8r-undo-<record_id>.tmp`, `fsync`s it, runs `before_replace_hook`, re-verifies no symlinks and `recheck.matches_exact(expected_snapshot)`, clears read-only, and calls `os.replace()` — unlinking the temp file on any error | Aborts cleanly without overwriting concurrent edits or leaving `.sk8r-undo-*` temp files behind |
| Q8 | `apply_bounded_append_undo` | Re-checks `recheck.matches_metadata(snap)` and re-hashes `read_slice(target, append_offset, append_length)` after `before_replace_hook` before truncating in place with `os.fsync()` | Detects concurrent modifications to metadata or the appended tail before truncating |
| Q9 | `UndoStore.apply_undo` | Checks `current_plan.is_empty` and `dry_run` before enforcing `confirmed`/`confirm_fn`, and updates `blocked_paths` dynamically across the apply loop | Empty plans and dry runs perform no mutations so they do not require confirmation; dynamic blocking ensures a runtime apply failure also prevents older records on that path from running |

## Verification & honest gaps

**Proven in `tests/test_undo.py` and `tests/test_core_e2e.py`:**

- `test_confirmation_required_and_chained_create_modify_append_undo_cleanly` — `ConfirmationRequiredError` when unconfirmed, `cancelled=True` when declined, read-only file handling, and a 4-step chain (`dir_created` + `created` + `modified` + bounded `appended`) planning and undoing cleanly including removing the created directory.
- `test_user_edited_file_blocks_overlapping_older_changes_and_keeps_backup` — a human edit after two `sk8r` writes blocks both the newer and older records on that path (`"newer change"`), leaves the human edit intact, and preserves the backup file.
- `test_planned_entries_skipped_and_damaged_history_protects_affected_path` — uncommitted `record_planned()` entries are skipped, corrupt JSON and missing-checksum committed records surface in `plan.damaged`, affected paths remain protected, and unrelated valid paths still undo.
- `test_corrupted_backup_and_concurrent_edit_during_restore_are_safe` — a tampered backup fails planning (`will_undo=False`), and a concurrent edit injected via `set_before_replace_hook()` aborts restoration, preserves the newer content and intact backup, and leaves no `.sk8r-undo-*` staging files.
- `test_all_seven_core_parts_work_together_in_isolated_worktree` — end-to-end undo of setup-created and updated files inside a linked Git worktree.

**Remaining untested or best-effort edges:**

- `deleted` record planning and restoration (including recreating missing parent folders and blocking when a file already exists at `target`), as well as non-bounded (full-backup) `appended` records.
- `dry_run=True` mode and empty-plan early return in `apply_undo()`.
- Symlink / reparse-point refusal and `.git` / out-of-project path rejection inside `plan.py` and `apply.py`.
- Duplicate receipts from two `UndoStore` instances (each reads the IDs from the file, but no test covers it) and non-normalized `DamagedRecord.relative_path` passed into `apply_undo()` via a custom `UndoPlan`.
- Standalone bounded-append undo when an external edit modifies prefix bytes before `append_offset` without changing file size or the appended tail, and `OSError` propagation from `read_slice()`.
- OS-level TOCTOU window between the final `snapshot_file()` check and `os.replace()`/`unlink()`/`truncate()`, parent directory `fsync` omission in `atomic_restore_bytes()`, and empty parent directories left behind if a `deleted` restore fails after `mkdir()`.
