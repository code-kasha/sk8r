# Core Safewrite (`sk8r.core.safewrite`)

## Summary

`sk8r.core.safewrite` is the shared file-mutation layer for `sk8r`: it handles workspace locking, file snapshotting, verified pre-edit backups, atomic staged replacement, O(chunk) log appends, safe directory creation, and backed-up deletion.

Every project write is treated as reversible and potentially racing against a human editor or another process: unsafe paths, symlinks/junctions, and non-regular files are refused, existing files are backed up and read-back verified before mutation, stale snapshots reject overwrites while preserving unfinished bytes, and `on_commit` callbacks fire only after completed non-local mutations.

**Layout:** Package (`safewrite/`) divided by mutation primitive — lockfile (`lock.py`) and its diagnosis (`lock_info.py`), ignore files for private folders (`ignore.py`), snapshots/digests (`snapshot.py`), verified backups (`backup.py`), unlocked dir/delete ops (`file_ops.py`), atomic staged replacement (`atomic.py`), O(chunk) in-place append (`append.py`), and the `SafeFileWriter` facade (`writer.py`).

## Minimal runnable example

Run with `sk8r` installed (or `src` on `PYTHONPATH`) (uses a temporary folder only):

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.core.errors import ConcurrentChangeError
from sk8r.core.safewrite import SafeFileWriter, snapshot_file

with TemporaryDirectory() as folder:
    root = Path(folder) / "day-trip"
    root.mkdir()
    writer = SafeFileWriter(root, state_dir=Path(folder) / "state")
    path = root / "trip.txt"
    first = writer.write_text("trip.txt", "Saturday")
    assert first.backup_path is None
    original = snapshot_file(path)
    saved = writer.write_text("trip.txt", "Sunday", expected_snapshot=original)
    assert saved.backup_path is not None
    assert saved.backup_path.read_bytes() == b"Saturday"

    try:
        writer.write_text("trip.txt", "Monday", expected_snapshot=original)
    except ConcurrentChangeError:
        assert path.read_bytes() == b"Sunday"
        print("The newer plan survived.")
    else:
        raise AssertionError("A stale edit replaced the newer plan")
```

## Reading order & file guide

Read the ten implementation files in this order:

1. `os_lock.py` — OS-managed non-blocking lock primitives (`WIN_LOCK_OFFSET`, `try_lock_fd()`, `unlock_fd()`, `read_lock_bytes()`, `write_whole()`) and `publish_lockfile()`, using `fcntl.flock` on POSIX and `msvcrt.locking` at byte offset `65536` on Windows (`SW-D5`).
2. `lock_info.py` — Lockfile parsing and diagnosis: `inspect_lock_file()`, `describe_lock_bytes()`, and `held_by_older_version()`. Advise deleting a lockfile only when nothing else can clear it (`SW-D5`).
3. `lock.py` — `WorkspaceLock` (OS-managed crash-releasing lockfile acquisition, JSON identity stamp, and release). Keep lockfile acquisition fail-fast by default (`SW-D5`).
4. `snapshot.py` — Frozen dataclasses (`FileSnapshot`, `WriteReceipt`), `snapshot_file()`, hashing/tail-digest helpers, `clear_readonly()`, and `fsync_directory()`. Keep torn-read detection (`Q3`) and symlink/regular-file checks (`SW-D6`) intact.
5. `backup.py` *(high-stakes durability layer)* — `verify_backup_file()`, `write_verified_backup()`, `backup_existing_file()`, and `preserve_unfinished_bytes()`.
   - **Invariants:** Backups are always staged to a temp file, `fsync`ed, atomically renamed, and read-back verified by length and SHA-256 before any target file is mutated (`SW-D2`).
   - **Safe edit boundaries:** Customizing backup naming or `unfinished/` formatting is safe; never skip read-back verification or mutate a target before backup succeeds.
   - **Verify:** `test_backup_verification_and_write_failure_abort_untouched`, `test_concurrent_edit_create_and_replace_error_preserve_unfinished`.
6. `file_ops.py` — Component-wise `ensure_parents_safe()`, unlocked `ensure_dir_unlocked()`, and backed-up `remove_file_unlocked()`. Always walk every parent segment and refuse links/reparse points (`SW-D6`).
7. `atomic.py` *(high-stakes mutation engine)* — `write_atomic_bytes()` for same-directory staging, pre-replace drift/link re-check, `clear_readonly()`, and `os.replace()`.
   - **Invariants:** Stage in `target.parent` (same filesystem), re-check `assert_no_links_within()` and exact snapshot right before `os.replace()`, always unlink the stage file on error, and preserve unfinished bytes on conflict or replace failure (`SW-D2`, `SW-D3`, `Q8`).
   - **Safe edit boundaries:** Adding diagnostic metadata to receipts is safe; never weaken the pre-replace snapshot check or leave `.sk8r-stage-*` files behind on failure.
   - **Verify:** `test_concurrent_edit_create_and_replace_error_preserve_unfinished`, `test_lock_contention_readonly_replace_and_concurrent_appends`.
8. `append.py` *(high-stakes mutation engine)* — `append_existing_bytes()` for O(chunk) in-place append with tail-window check and best-effort `truncate()` rollback.
   - **Invariants:** Always write a verified `.append` chunk backup before opening `"r+b"`, re-verify tail digest and EOF offset (`handle.tell() == before.size`), and truncate back to `before.size` on `OSError` (`SW-D4`).
   - **Safe edit boundaries:** Tuning `APPEND_TAIL_WINDOW_BYTES` is safe; never switch appends back to O(N) full-file copies.
   - **Verify:** `test_lock_contention_readonly_replace_and_concurrent_appends`, `test_log_tail_is_bounded_and_append_scales_linearly`.
9. `ignore.py` — decides when a state folder gets a `*` ignore file, and adds or removes the one in the handoffs folder. Never overwrite an existing `.gitignore` (`SW-D8`).
10. `writer.py` — `SafeFileWriter`, the public facade enforcing `local_mode` containment, workspace locking, dispatch to `atomic.py`/`append.py`/`file_ops.py`, and post-commit `on_commit` callbacks (`SW-D6`, `SW-D7`).

External callers import the public API (`SafeFileWriter`, `FileSnapshot`, `WriteReceipt`, `WorkspaceLock`, `new_record_id`, `read_tail_digest`, `sha256_bytes`, `sha256_file`, `snapshot_file`) from `sk8r.core.safewrite` (`__init__.py`).

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `WIN_LOCK_OFFSET` | `os_lock.py` | SW-D5 |
| `try_lock_fd` | `os_lock.py` | SW-D5 |
| `unlock_fd` | `os_lock.py` | SW-D5 |
| `read_lock_bytes` | `os_lock.py` | SW-D5 |
| `write_whole` | `os_lock.py` | SW-D5 |
| `publish_lockfile` | `os_lock.py` | SW-D5 |
| `MAX_LOCK_BYTES` | `lock_info.py` | SW-D5 |
| `OS_LOCK_MARK` | `lock_info.py` | SW-D5 |
| `RELEASED_STAMP` | `lock_info.py` | SW-D5 |
| `current_pid_namespace` | `lock_info.py` | SW-D5 |
| `describe_lock_bytes` | `lock_info.py` | SW-D5 |
| `inspect_lock_file` | `lock_info.py` | SW-D5, Q6 |
| `held_by_older_version` | `lock_info.py` | SW-D5 |
| `WorkspaceLock` | `lock.py` | SW-D1, SW-D5 |
| `WorkspaceLock.acquire` | `lock.py` | SW-D5, Q6 |
| `WorkspaceLock.release` | `lock.py` | SW-D5 |
| `APPEND_TAIL_WINDOW_BYTES` | `snapshot.py` | SW-D4 |
| `new_record_id` | `snapshot.py` | SW-D1, Q1 |
| `sha256_bytes` | `snapshot.py` | SW-D2, SW-D4 |
| `sha256_file` | `snapshot.py` | SW-D3, Q3 |
| `read_descriptor` | `snapshot.py` | SW-D5, SW-D6 |
| `read_regular_bytes` | `snapshot.py` | SW-D6 |
| `read_tail_digest` | `snapshot.py` | SW-D4 |
| `fsync_directory` | `snapshot.py` | SW-D2, SW-D3, Q5 |
| `clear_readonly` | `snapshot.py` | SW-D3, SW-D4, Q4 |
| `FileSnapshot` | `snapshot.py` | SW-D1, SW-D3, Q2 |
| `FileSnapshot.matches_metadata` | `snapshot.py` | SW-D3, SW-D4 |
| `FileSnapshot.matches_exact` | `snapshot.py` | SW-D3, Q2 |
| `snapshot_file` | `snapshot.py` | SW-D3, SW-D6, Q3 |
| `WriteReceipt` | `snapshot.py` | SW-D1, SW-D4, SW-D7 |
| `verify_backup_file` | `backup.py` | SW-D2 |
| `write_verified_backup` | `backup.py` | SW-D2, Q5 |
| `backup_existing_file` | `backup.py` | SW-D2 |
| `preserve_unfinished_bytes` | `backup.py` | SW-D2 |
| `ensure_parents_safe` | `file_ops.py` | SW-D6 |
| `remove_file_unlocked` | `file_ops.py` | SW-D2, SW-D6, SW-D7, Q4 |
| `ensure_dir_unlocked` | `file_ops.py` | SW-D6, SW-D7 |
| `write_atomic_bytes` | `atomic.py` | SW-D2, SW-D3, SW-D6, Q8 |
| `append_existing_bytes` | `append.py` | SW-D2, SW-D4, SW-D6, Q4 |
| `SafeFileWriter` | `writer.py` | SW-D1, SW-D6 |
| `SafeFileWriter.set_commit_callback` | `writer.py` | SW-D7 |
| `SafeFileWriter.add_commit_callback` | `writer.py` | SW-D7 |
| `SafeFileWriter.add_preflight_callback` | `writer.py` | SW-D7 |
| `SafeFileWriter.has_commit_callback` | `writer.py` | SW-D7 |
| `SafeFileWriter.lock` | `writer.py` | SW-D5 |
| `SafeFileWriter.write_bytes` | `writer.py` | SW-D3, SW-D5 |
| `SafeFileWriter.write_text` | `writer.py` | SW-D3, SW-D5 |
| `SafeFileWriter.append_bytes` | `writer.py` | SW-D4, SW-D5, Q7 |
| `SafeFileWriter.ensure_dir` | `writer.py` | SW-D5, SW-D6, SW-D7 |
| `SafeFileWriter.remove_file` | `writer.py` | SW-D5, SW-D7 |
| `SafeFileWriter._resolve_target` | `writer.py` | SW-D6, Q9 |
| `SafeFileWriter._notify_commit` | `writer.py` | SW-D7 |
| `SafeFileWriter.sync_ignore_file` | `writer.py` | SW-D8 |
| `IGNORE_NAME` | `ignore.py` | SW-D8 |
| `STATE_DIR_NAME` | `ignore.py` | SW-D8 |
| `STATE_IGNORE_CONTENT` | `ignore.py` | SW-D8 |
| `state_needs_ignore` | `ignore.py` | SW-D8 |
| `add_ignore_file` | `ignore.py` | SW-D8 |
| `remove_ignore_file` | `ignore.py` | SW-D8 |
| `sync_folder_ignore` | `ignore.py` | SW-D8 |

## Conscious decisions

### SW-D1: Ten files by mutation primitive with a narrow public facade

- **Where:** `os_lock.py`, `lock_info.py`, `lock.py`, `snapshot.py`, `backup.py`, `file_ops.py`, `atomic.py`, `append.py`, `ignore.py`, `writer.py`, `__init__.py`.
- **Problem:** Placing locking, file snapshotting, backup verification, in-place append logic, and full-file staged replacement in one file blurs distinct safety boundaries and breaches the repository's file-size ceiling; splitting to one file per symbol scatters tightly paired helpers across many tiny files.
- **Chosen design:** Organize into ten single-responsibility modules — OS lock primitives (`os_lock.py`), lock diagnosis (`lock_info.py`), lockfile (`lock.py`), snapshots/digests (`snapshot.py`), verified backups (`backup.py`), unlocked dir/delete ops (`file_ops.py`), atomic staged replacement (`atomic.py`), O(chunk) in-place append (`append.py`), ignore files for private folders (`ignore.py`), and `SafeFileWriter` orchestration (`writer.py`) — with `__init__.py` re-exporting only the public writer, lock, dataclasses, and snapshot/digest helpers. `[Intent]`
- **Ruled out:** A single monolithic `safewrite.py` (exceeds the repository's 300-line file limit and mixes atomic replacement with in-place append rollback), or one-file-per-symbol layouts (splits tightly coupled pairs such as `FileSnapshot` and `snapshot_file`).
- **Limits & failure modes:** Cross-cutting changes (such as adding a field to `WriteReceipt` or altering failure-preservation semantics) touch `snapshot.py`, `backup.py`, `file_ops.py`, `atomic.py`, `append.py`, and `writer.py` together; internal callers importing submodules directly bypass `__init__.py`.
- **Reconsider if:** `writer.py` exceeds the repository file-size ceiling or takes on another unrelated responsibility.

### SW-D2: Verified backup before mutation and unfinished-byte preservation on failure

- **Where:** `backup.py` (`verify_backup_file`, `write_verified_backup`, `backup_existing_file`, `preserve_unfinished_bytes`), `atomic.py` (`write_atomic_bytes`), `append.py` (`append_existing_bytes`).
- **Problem:** Mutating or deleting an existing file before a verified backup exists risks permanent data loss if the operation fails or needs undo; aborting a write on a race or OS error without saving the proposed content discards work the caller already generated.
- **Chosen design:**
  - `write_verified_backup()` writes payloads into `.<record_id><suffix>.<random>.tmp` inside `backups_dir`, calls `flush()` and `os.fsync()`, atomically promotes the file via `os.replace()`, calls `fsync_directory(backups_dir)`, and then re-reads and checks both byte length and SHA-256 via `verify_backup_file()` (or an injected `backup_verifier`).
  - `backup_existing_file()` reads the target, confirms its length and SHA-256 still match `before_snapshot` (raising `ConcurrentChangeError` on drift), and writes a verified `.bak` copy before staging or unlinking.
  - `append_existing_bytes()` writes a verified `.append` backup of the appended chunk before opening the target for writing.
  - On `ConcurrentChangeError` or post-staging replace/append errors, `preserve_unfinished_bytes()` best-effort writes the proposed bytes to `unfinished_dir/<record_id>.part` (with `flush()` + `os.fsync()`), records `preserved_path` in `exc.details`, and returns `None` if preservation hits an `OSError`. `[Intent]` `[Tested: test_backup_verification_and_write_failure_abort_untouched]` `[Tested: test_concurrent_edit_create_and_replace_error_preserve_unfinished]`
- **Ruled out:** Writing backups directly to final `.bak` paths without temp-file rename or read-back verification (truncated or corrupt backups could pass unnoticed), or dropping proposed bytes on conflict/error.
- **Evidence:** `test_backup_verification_and_write_failure_abort_untouched` corrupts the backup in a custom `backup_verifier` and blocks `backups_dir` with a regular file, proving `BackupVerificationError` and `BackupError` leave the target untouched with zero `on_commit` callbacks; `test_concurrent_edit_create_and_replace_error_preserve_unfinished` proves stale-snapshot and `os.replace` failures save the proposed content to `unfinished_dir` and expose `preserved_path`. `[Tested: test_backup_verification_and_write_failure_abort_untouched]` `[Tested: test_concurrent_edit_create_and_replace_error_preserve_unfinished]`
- **Limits & failure modes:**
  - `backup_existing_file()` and `verify_backup_file()` read entire files into memory (`read_bytes()`), which is unsuitable for very large files. `[Untested]`
  - If writing the stage file itself fails with `OSError` in `write_atomic_bytes()`, the stage file is unlinked and `Sk8rError` is raised without calling `preserve_unfinished_bytes()`; preservation covers stale-snapshot checks and the post-staging replace/append blocks. `[Untested]`
  - `preserve_unfinished_bytes()` writes directly to `<record_id>.part` (without temp-file swap or `fsync_directory()`) and silently returns `None` on `OSError` (for example, disk full). `[Untested]`
  - `fsync_directory()` is a no-op on Windows (`os.name == "nt"`) and ignores `OSError` on POSIX. `[OS behavior]` `[Untested]`

### SW-D3: Same-directory staging, pre-replace drift check, and `os.replace` atomic swap

- **Where:** `writer.py` (`SafeFileWriter.write_bytes`, `SafeFileWriter.write_text`), `atomic.py` (`write_atomic_bytes`), `snapshot.py` (`FileSnapshot`, `snapshot_file`, `sha256_file`, `clear_readonly`, `fsync_directory`).
- **Problem:** Writing directly over a target file risks leaving truncated bytes on error or crash, while staging in a separate temp directory can fail across filesystems (`EXDEV`). Meanwhile, an external editor or tool can modify or create the target between the caller's read and the final swap.
- **Chosen design:**
  - Capture `before = snapshot_file(target, include_hash=True)` (`exists`, `size`, `mtime_ns`, `dev`, `ino`, `sha256`) and require `before.matches_exact(expected_snapshot)` when `expected_snapshot` is supplied.
  - Write the new bytes to `target.parent / f".sk8r-stage-{record_id}.tmp"`, flush, `os.fsync()`, and on POSIX preserve the original file's permission bits (`stat.S_IMODE`) when replacing an existing file.
  - Immediately before replacement, run optional `before_replace_hook`, re-check `assert_no_links_within(base, target, check_target=True)`, and re-verify `snapshot_file(target, include_hash=True).matches_exact(before)`.
  - If `before.exists`, call `clear_readonly(target)` so read-only files can be replaced on Windows, then swap with `os.replace(stage_path, target)` and call `fsync_directory(target.parent)`.
  - On `(Sk8rError, OSError)` after staging, always unlink `stage_path` (`missing_ok=True`) before re-raising. `[Intent]` `[Tested: test_concurrent_edit_create_and_replace_error_preserve_unfinished]` `[Tested: test_lock_contention_readonly_replace_and_concurrent_appends]`
- **Ruled out:** In-place overwrites (not atomic on failure or crash) and staging inside `state_dir` (may reside on a different mount or drive than `project_root`, preventing atomic `os.replace`). `[OS behavior]`
- **Evidence:** `test_concurrent_edit_create_and_replace_error_preserve_unfinished` injects a file creation inside `before_replace_hook`, confirming `ConcurrentChangeError` preserves the racing file and leaves zero `.sk8r-stage-*` files; `test_lock_contention_readonly_replace_and_concurrent_appends` confirms a read-only file is backed up and replaced cleanly. `[Tested: test_concurrent_edit_create_and_replace_error_preserve_unfinished]` `[Tested: test_lock_contention_readonly_replace_and_concurrent_appends]`
- **Limits & failure modes:**
  - The pre-replace `snapshot_file()` narrows the TOCTOU window rather than closing it in the kernel: an external edit occurring *between* that check and `os.replace()` can still be overwritten. `[OS behavior]` `[Untested]`
  - `os.replace()` replaces the target inode with the new stage file rather than preserving original permissions, ACLs, or extended attributes; if `os.replace()` fails after `clear_readonly(target)`, the write bit is not restored. `[OS behavior]` `[Untested]`
  - Hard process termination (`SIGKILL` / `TerminateProcess`) after staging leaves a `.sk8r-stage-<record_id>.tmp` file in `target.parent`. `[OS behavior]` `[Untested]`

### SW-D4: O(chunk) in-place append with tail-window check and best-effort truncate rollback

- **Where:** `append.py` (`append_existing_bytes`), `snapshot.py` (`APPEND_TAIL_WINDOW_BYTES`, `read_tail_digest`), `writer.py` (`SafeFileWriter.append_bytes`).
- **Problem:** Append-only files such as `log.md` grow over time; copying the full file into a `.bak` backup and staging a full rewrite on every append makes N appends cost O(N²) disk writes and O(N²) backup storage.
- **Chosen design:**
  - Reject empty `chunk` with `Sk8rError`.
  - If the target does not yet exist, delegate to `write_atomic_bytes(..., expected_snapshot=before, kind="created")` so creation uses the standard atomic staged path.
  - For an existing file, snapshot metadata without hashing (`include_hash=False`), optionally prepend `b"\n"` under the write lock when `ensure_leading_newline=True` and the file does not end with `\n`, hash only the trailing `APPEND_TAIL_WINDOW_BYTES` (`1024`) bytes via `read_tail_digest()`, and write a verified `.append` backup of `chunk` alone. `[Tested: test_safewrite_lock_permission_retry_newline_and_multi_callbacks]`
  - After optional `before_replace_hook`, re-check symlinks, `recheck.matches_metadata(before)`, and `read_tail_digest(target, recheck.size) == before_tail`.
  - Open `"r+b"`, seek to `os.SEEK_END`, verify `handle.tell() == before.size`, then write `chunk`, `flush()`, and `os.fsync()`. If writing raises `OSError`, attempt `handle.truncate(before.size)`, `flush()`, and `os.fsync()` (swallowing secondary `OSError`), preserve `chunk` in `unfinished_dir`, and raise `Sk8rError`.
  - Record `append_offset`, `append_length`, and `append_sha256` on `WriteReceipt` so `UndoStore` can verify and truncate the exact slice. `[Intent]` `[Tested: test_lock_contention_readonly_replace_and_concurrent_appends]` `[Tested: test_log_tail_is_bounded_and_append_scales_linearly]`
- **Ruled out:** Full-file `.bak` + full-file staged rewrite on every append (causes quadratic backup storage and quadratic read/write amplification on long logs).
- **Evidence:** `test_log_tail_is_bounded_and_append_scales_linearly` measures 8, 16, and 32 appends and confirms total backup size stays `<= log_size` and both backup bytes and bytes read scale linearly (`< 2.3x` per doubling); `test_lock_contention_readonly_replace_and_concurrent_appends` confirms 6 concurrent appending threads preserve every line with 6 distinct `record_id`s. `[Tested: test_log_tail_is_bounded_and_append_scales_linearly]` `[Tested: test_lock_contention_readonly_replace_and_concurrent_appends]`
- **Limits & failure modes:**
  - Because `append_existing_bytes()` checks only metadata and the final `1024` bytes, an external in-place modification earlier in the file that preserves size, mtime, inode, and the last 1024 bytes goes undetected. `[Untested]`
  - In-place append is not crash-atomic: hard termination mid-write can leave a partial chunk at EOF; `truncate(before.size)` rollback only runs on Python-caught `OSError` and silently ignores secondary `OSError`. `[OS behavior]` `[Untested]`
  - The `OSError` truncate rollback path and mid-append `ConcurrentChangeError` paths (`read_tail_digest` mismatch or `handle.tell() != before.size`) have no dedicated unit test. `[Untested]`

### SW-D5: OS-managed crash-releasing lockfile (`flock` / `msvcrt.locking`) with caller timeout and `lock_held` opt-in

On Windows, opening a lock can briefly fail while another process releases it. Retry until the caller's deadline.
Python's `os.open` can lose the Windows error number. In that case a diagnostic `CreateFile` opens only an existing
file without following the final reparse point. Sharing and lock violations mean busy. Other permission failures
report denied access and mention sandbox restrictions. The diagnostic handle never grants a lock or writes data.

- **Where:** `os_lock.py` (`WIN_LOCK_OFFSET`, `try_lock_fd`, `unlock_fd`, `read_lock_bytes`), `lock_info.py` (`inspect_lock_file`, `describe_lock_bytes`, `held_by_older_version`), `lock.py` (`WorkspaceLock`), `writer.py` (`SafeFileWriter.lock`, `SafeFileWriter.write_bytes`, `SafeFileWriter.write_text`, `SafeFileWriter.append_bytes`, `SafeFileWriter.ensure_dir`, `SafeFileWriter.remove_file`).
- **Problem:** Concurrent `sk8r` commands or threads writing to the same workspace can interleave snapshots, backups, and replacements; exclusive-create lockfiles (`O_CREAT | O_EXCL`) survive hard process termination (`SIGKILL` / `TerminateProcess`) and permanently block later runs. Meanwhile, multi-step core operations (such as undo or setup) need to hold the workspace `"write"` lock across several `SafeFileWriter` calls without deadlocking on themselves.
- **Chosen design:**
  - `WorkspaceLock.acquire()` validates private-state paths, opens `state_dir/locks/<name>.lock` (`O_RDWR`, with `O_NOFOLLOW` on POSIX), and acquires a non-blocking OS-managed lock via `try_lock_fd()` (`fcntl.flock(LOCK_EX | LOCK_NB)` on POSIX, `msvcrt.locking(LK_NBLCK, 1)` at `WIN_LOCK_OFFSET = 65536` on Windows so unbuffered diagnostic reads of bytes `0..4095` via `read_lock_bytes()` succeed while locked).
  - sk8r 0.4.0 and earlier hold the lock by the lockfile existing, without an OS lock. A stamp without `"lock":"os"` comes from such a version, so `held_by_older_version()` reports busy unless that process is confirmed dead. An older version creates its lockfile empty, then stamps it without checking that the whole stamp was written, so an empty lockfile, or one with contents sk8r doesn't recognise, always counts as held and is never written to. That also protects an ordinary file hard-linked to the lockfile path. This version never leaves one: `publish_lockfile()` writes `RELEASED_STAMP` to a staged file and moves it into place without replacing anything (`os.link` on POSIX, `os.rename` on Windows), and stamps are padded to a fixed size and overwritten in one write. An incomplete write is an error, and the file it created is removed. `[Tested: test_lock_waits_for_older_version_and_leaves_no_lockfile_behind]`
  - On POSIX it then confirms that the path still names the file it locked, and retries if another command removed or replaced it.
  - Once locked, it writes JSON identity metadata (`lock`, `id`, `pid`, `host`, `os`, `pid_ns`, `time_ns`) and calls `os.fsync()`. On contention, it closes its FD and polls every `poll_interval` (`0.01s`) until `time.monotonic() >= deadline`, then calls `inspect_lock_file()` and raises `LockBusyError` with structured diagnostics (`state`, `pid`, `host`, `guidance`).
  - `release()`, and an acquire that fails after locking, write `RELEASED_STAMP` and remove the lockfile, so older versions aren't blocked by a leftover. POSIX unlinks while still holding the OS lock, and only if the path still names the locked file; the check after locking closes the `flock`+`unlink` race. Windows unlinks after closing, retrying for about `0.25s` while the released stamp is still there. `[Tested: test_release_keeps_a_lockfile_that_replaced_the_original]`
  - `SafeFileWriter.write_bytes()`, `write_text()`, `ensure_dir()`, and `remove_file()` accept `lock_held: bool = False`, using `nullcontext()` when a caller already holds `writer.lock("write")`. `[Intent]` `[Tested: test_lock_contention_readonly_replace_and_concurrent_appends]` `[Tested: test_os_lock_releases_immediately_after_subprocess_hard_kill]`
- **Ruled out:** Keeping an emptied lockfile after release (0.4.0 reads it as malformed and refuses every write), and `O_CREAT | O_EXCL` lockfiles with manual stale removal (leaves stale locks on hard crashes and risks Windows open-handle orphan locks on release).
- **Evidence:** `test_os_lock_releases_immediately_after_subprocess_hard_kill` kills a subprocess holding `WorkspaceLock` and confirms immediate re-acquisition with `timeout_seconds=0.0`; `test_lock_contention_readonly_replace_and_concurrent_appends` confirms immediate `LockBusyError` when `lock_timeout_seconds=0.0` and serialized completion across 6 worker threads when `lock_timeout_seconds=5.0`. `[Tested: test_os_lock_releases_immediately_after_subprocess_hard_kill]` `[Tested: test_lock_contention_readonly_replace_and_concurrent_appends]`
- **Limits & failure modes:**
  - OS kernel locks are per-host, per-OS: mixed native-Windows + WSL processes or network filesystems (SMB/NFS) remain best-effort. `[OS behavior]` `[Untested]`
  - Deleting the lockfile by hand while a command runs lets a second command in on POSIX; Windows refuses the deletion. Guidance suggests deletion only for a link, an empty or unrecognised lockfile, a stamp from 0.4.0 or earlier, or a released leftover that blocks 0.4.0.
  - After a crash of this version, the leftover stamp still blocks 0.4.0 until this version writes again. The same happens on Windows if another program keeps the lockfile open for longer than the `0.25s` of removal retries. `Doctor` reports the leftover. `[Tested: test_lockfile_is_never_empty_and_failed_acquire_or_open_reader_is_not_hidden]`
  - An empty or unrecognised lockfile left by a crashed older version must be deleted by hand, as with 0.4.0 itself. This version can leave one too: if a crash interrupts the exclusive create used where hard links don't exist, or if the disk refuses both a stamp and its cleanup. `[Untested]`
  - A crash while publishing can leave a small `.<name>.lock.<id>.tmp` file in `locks/`. It never blocks anything and can be deleted. `[Untested]`
  - A hard link to a file that itself holds a valid sk8r stamp is still written to. `[Untested]`
  - Turns aren't shared out fairly. On Windows, a 0.4.0 process that takes the lock again and again can keep this version waiting until its timeout. `[Untested]`
    - **Impact:** Small. sk8r's own commands don't wait for a busy lock (`lock_timeout_seconds=0.0`), so only Python callers that set a timeout are affected, and only while 0.4.0 runs nonstop. With 0.25s between turns, both versions got equal turns.
    - **Cause:** This version prepares its lockfile (about 1.5 to 2 ms) only after it sees that the path is free, and 0.4.0 creates its own file first.
    - **Possible fix, not applied:** Prepare the staged lockfile while waiting, and poll every 1 ms instead of 10 ms. Both changes are needed. In a prototype on 2026-12-24 (two processes of each version, 7s, Windows), turns went from about 440 for 0.4.0 and 35 for this version to about 130 and 505, with no overlaps or timeouts. It still needs a less one-sided poll interval, cleanup of the staged file on failure, a test, Linux checks and a review.
  - `WorkspaceLock` coordinates only callers sharing the same `state_dir/locks/<name>.lock`; external editors and Git processes ignore it.
  - `append_bytes()` does not accept `lock_held`, so invoking it while already holding `writer.lock("write")` will raise `LockBusyError` (or block until timeout). `[Untested]`

### SW-D6: Path containment, symlink/reparse-point refusal, regular-file checks, and `local_mode` isolation

- **Where:** `writer.py` (`SafeFileWriter.__init__`, `SafeFileWriter._resolve_target`), `file_ops.py` (`ensure_parents_safe`, `ensure_dir_unlocked`, `remove_file_unlocked`), `snapshot.py` (`snapshot_file`), `atomic.py` (`write_atomic_bytes`), `append.py` (`append_existing_bytes`).
- **Problem:** Path traversal (`..`), backslashes, drive prefixes, NUL bytes, `.git/...` targets, symlinks, Windows directory junctions/reparse points, or non-regular files (directories, FIFOs, device nodes) could escape the workspace or corrupt Git internals; in `local_mode`, `sk8r` must never modify project files at all.
- **Chosen design:**
  - `_resolve_target()` enforces two boundaries: project writes (`local_state=False`) are refused when `self.local_mode` is `True` (`UnsafePathError`) and otherwise validated through `resolve_project_path(self.project_root, relative_path, allow_git_dir=False, check_target_symlink=True)`; state writes (`local_state=True`) resolve under `self.state_dir` with `allow_git_dir=True` while still checking symlinks/reparse points.
  - `ensure_parents_safe()` walks parent segments from `base` one part at a time, refusing symlinks/reparse points (`SymlinkRefusedError`) and non-directory paths (`NonRegularFileError`) before calling `mkdir()`.
  - `snapshot_file()` calls `is_link_or_reparse()` and `os.lstat()`, refusing links (`SymlinkRefusedError`) and non-regular files (`NonRegularFileError`).
  - Every mutating path (`write_atomic_bytes`, `append_existing_bytes`, `remove_file_unlocked`) re-runs `assert_no_links_within(base, target, check_target=True)` right before the final disk mutation. `[Intent]` `[Tested: test_unsafe_paths_symlinks_junctions_and_local_mode_are_refused]`
- **Ruled out:** Checking `Path.resolve()` once up front without walking intermediate components or re-checking before mutation, which misses links created during staging and reparse-point edge cases.
- **Evidence:** `test_unsafe_paths_symlinks_junctions_and_local_mode_are_refused` proves rejection of `""`, `"a\x00b"`, `"../out.txt"`, `"/etc/passwd"`, `"C:/x.txt"`, `"a\\b.txt"`, `".git/config"`, `"./a.txt"`, directory targets (`NonRegularFileError`), Windows junctions (`mklink /J`) and POSIX symlinks (`SymlinkRefusedError`), and project writes under `local_mode=True` while permitting `local_state=True` writes. `[Tested: test_unsafe_paths_symlinks_junctions_and_local_mode_are_refused]`
- **Limits & failure modes:**
  - Link checks are user-space path walks (`os.lstat` + Windows reparse attribute `0x0400`) rather than kernel directory-fd `O_NOFOLLOW` / `openat` operations, so a racing attacker replacing a parent directory with a link *between* the final `assert_no_links_within()` and `os.replace()` / `open()` / `unlink()` could still win the race. `[OS behavior]` `[Untested]`
  - Passing `allow_git_dir=True` for `local_state=True` allows `state_dir` itself to live inside `.git/sk8r`, and also permits a `local_state=True` relative path starting with `.git/` inside `state_dir`.

### SW-D7: Post-commit `WriteReceipt` notifications with `local_only` filtering

- **Where:** `snapshot.py` (`WriteReceipt`), `writer.py` (`SafeFileWriter.set_commit_callback`, `SafeFileWriter.has_commit_callback`, `SafeFileWriter._notify_commit`, `SafeFileWriter.ensure_dir`, `SafeFileWriter.remove_file`), `file_ops.py` (`remove_file_unlocked`, `ensure_dir_unlocked`).
- **Problem:** Undo history (`UndoStore`) must record every completed project mutation (creates, modifies, appends, deletes, and new directories) without recording aborted writes, no-op `ensure_dir()` calls, or `sk8r`'s own internal state writes (which would infinitely recurse when `UndoStore` appends to its history file through `SafeFileWriter`).
- **Chosen design:**
  - Completed operations return a frozen `WriteReceipt` (`committed=True`, `kind` in `"created"`, `"modified"`, `"appended"`, `"deleted"`, `"dir_created"`, before/after snapshots, `backup_path`, `local_only`, and append metadata for `"appended"`).
  - `_run_preflight()` invokes registered preflight callbacks (`add_preflight_callback()`) under the write lock before mutating non-local targets so unwritable undo state fails before touching the target file. `_notify_commit()` invokes all registered commit callbacks (`add_commit_callback()` / `set_commit_callback()`) strictly after the disk mutation completes, and suppresses callbacks whenever `receipt.local_only` is `True`. `[Tested: test_safewrite_lock_permission_retry_newline_and_multi_callbacks]` `[Tested: test_undo_preflight_and_post_commit_primary_secondary_and_marker_failures]`
  - `ensure_dir()` returns `None` without notifying when the directory already exists, emitting a `"dir_created"` receipt only when it creates the folder.
  - `remove_file()` backs up the target via `backup_existing_file()`, re-checks symlinks and exact snapshot after `before_replace_hook`, clears read-only, unlinks the file, and emits a `"deleted"` receipt. `[Intent]` `[Tested: test_backup_verification_and_write_failure_abort_untouched]` `[Tested: test_confirmation_required_and_chained_create_modify_append_undo_cleanly]`
- **Ruled out:** Notifying before the mutation commits (pollutes undo history with failed writes) or notifying for `local_state=True` writes (causes recursive undo logging).
- **Evidence:** `test_backup_verification_and_write_failure_abort_untouched` proves `on_commit` is not invoked when backup creation or verification fails; `test_confirmation_required_and_chained_create_modify_append_undo_cleanly` proves `ensure_dir`, create/modify `write_text`, and `append_bytes` emit 4 undoable receipts via `set_commit_callback` without recursing on `UndoStore`'s `local_state=True` writes. `[Tested: test_backup_verification_and_write_failure_abort_untouched]` `[Tested: test_confirmation_required_and_chained_create_modify_append_undo_cleanly]`
- **Limits & failure modes:**
  - If `_on_commit(receipt)` raises an exception, the disk change has already happened and is not rolled back. `[Untested]`
  - `remove_file_unlocked()` calls `target.unlink()` without wrapping `OSError` into `Sk8rError`, and `remove_file()` has no dedicated unit test in `tests/test_safewrite.py`. `[Untested]`
  - When `ensure_dir_unlocked()` creates multiple missing parent folders via `ensure_parents_safe()`, only the leaf `target` receives a `"dir_created"` receipt. `[Untested]`

### SW-D8: Ignore files that keep private folders out of Git

- **Where:** `ignore.py` (`state_needs_ignore`, `add_ignore_file`, `sync_folder_ignore`), `writer.py` (`SafeFileWriter.lock`, `SafeFileWriter.sync_ignore_file`).
- **Problem:** A state folder inside the project holds backups of project files, and `git add -A` committed them.
- **Chosen design:** `SafeFileWriter.lock()` is the one step every write goes through that knows both the project and the state folder. It checks the folder before taking the lock and writes a `*` ignore file, which also hides itself, once the lock is held. It does so only if sk8r is about to create the folder, or the folder is empty, is named `.sk8r-state` in any letter case, or holds nothing but sk8r's own entries including `locks` (an interrupted first run). It never does so in the project root, a folder above it, or anywhere under `.git`. `[Intent]` `[Tested: test_state_folder_is_ignored_unless_it_may_hold_user_files]`
- **Failure modes:** An existing `.gitignore` is never changed, even if it doesn't hide the folder; Doctor reports what is left visible. If the ignore file can't be written, the write stops. Ignore files aren't in undo history: undoing one could expose a private file that undo left in place.
- **Ruled out:** Editing the project's own `.gitignore`, because that file is shared and belongs to the user.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `new_record_id` | Concatenates `prefix`, `time.time_ns()`, `os.getpid()`, and 12 hex chars of `uuid4()` | Prevents backup, stage, and unfinished filename collisions across fast back-to-back writes, threads, and processes |
| Q2 | `FileSnapshot.matches_exact` | Falls back to metadata-only equality whenever either snapshot has `sha256 is None` | Allows comparing absent or metadata-only snapshots cleanly, but callers requiring content checks must capture both snapshots with `include_hash=True` |
| Q3 | `snapshot_file` | Raises `ConcurrentChangeError` if `sha256_file()` reads a different byte count than `os.lstat().st_size` | Rejects a torn snapshot if the file is resized between `lstat()` and streaming its bytes |
| Q4 | `clear_readonly` | Checks `os.lstat()` and adds `stat.S_IWRITE` via `os.chmod()`, swallowing `OSError` | On Windows, `os.replace()`, `"r+b"` open, and `unlink()` fail with `PermissionError` on read-only targets even when the parent folder is writable |
| Q5 | `fsync_directory` | Returns immediately on Windows (`os.name == "nt"`) and swallows `OSError` on POSIX | Windows cannot `os.open()` a directory fd for `os.fsync()`, and some POSIX filesystems reject directory fsync with `OSError` |
| Q6 | `WorkspaceLock.acquire` | Defaults to `timeout_seconds=0.0` and writes JSON identity metadata after acquiring the OS lock | Fails fast instead of silently hanging interactive commands; OS locks release automatically on hard exit so the next write reclaims crashed locks without manual removal |
| Q7 | `SafeFileWriter.append_bytes` | Delegates nonexistent targets to `write_atomic_bytes(..., kind="created")` and rejects empty `chunk` with `Sk8rError` | Initial file creation gets atomic staged replacement and a `"created"` receipt, and zero-byte no-op appends are refused |
| Q8 | `write_atomic_bytes` | Skips `preserve_unfinished_bytes()` inside `except (Sk8rError, OSError)` when `exc` is `ConcurrentChangeError` | The pre-replace `ConcurrentChangeError` branch already preserved the unfinished bytes and populated `exc.details["preserved_path"]`, avoiding duplicate `.part` files |
| Q9 | `SafeFileWriter._resolve_target` | Passes `allow_git_dir=True` and bypasses the `local_mode` block when `local_state=True` | `resolve_state_dir()` defaults to `<gitdir>/sk8r`, so internal backups, locks, and undo logs must remain writable under `state_dir` even in `local_mode` |

## Verification & honest gaps

**Proven in `tests/test_safewrite.py` (and integration tests):**

- `test_backup_verification_and_write_failure_abort_untouched` — corrupted backups (`BackupVerificationError`) and unwritable backup folders (`BackupError`) leave targets untouched and emit no `on_commit` callbacks.
- `test_concurrent_edit_create_and_replace_error_preserve_unfinished` — stale `expected_snapshot`, racing file creation in `before_replace_hook`, and `os.replace` failures leave targets intact, clean up `.sk8r-stage-*` files, and preserve proposed content in `unfinished_dir` with `preserved_path`.
- `test_unsafe_paths_symlinks_junctions_and_local_mode_are_refused` — invalid relative paths, `.git` paths, directories (`NonRegularFileError`), Windows junctions and POSIX symlinks (`SymlinkRefusedError`), and `local_mode=True` project writes are refused while `local_state=True` writes succeed.
- `test_lock_contention_readonly_replace_and_concurrent_appends` — `WorkspaceLock` fails fast with `LockBusyError` under contention, read-only files are backed up and replaced, and 6 concurrent appending threads serialize cleanly with 6 unique `record_id`s.
- `test_log_tail_is_bounded_and_append_scales_linearly` (`tests/test_settings_records.py`) — `append_existing_bytes` / `read_tail_digest` keep backup storage `<= log_size` and scale linearly in bytes read and written.
- `test_confirmation_required_and_chained_create_modify_append_undo_cleanly` (`tests/test_undo.py`) — `ensure_dir`, `write_text`, and `append_bytes` deliver receipts through `set_commit_callback` without recursing on `UndoStore`'s `local_state=True` writes.

**Remaining untested or best-effort edges:**

- `remove_file()` / `remove_file_unlocked()` (missing file, stale snapshot, hook race, backup-before-unlink, and unwrapped `OSError` from `target.unlink()`).
- In-place append failure paths: `OSError` `handle.truncate(before.size)` rollback, mid-append `ConcurrentChangeError` (`read_tail_digest` mismatch or `handle.tell() != before.size`), and empty-chunk rejection.
- Hard process termination (`SIGKILL` / `TerminateProcess`) leaving `.sk8r-stage-*.tmp` files or partial in-place appends (OS locks release automatically on exit, though cross-OS/network filesystems remain best-effort).
- Kernel-level TOCTOU windows between the final `assert_no_links_within()` / `snapshot_file()` check and `os.replace()` / `open()` / `unlink()`.
- Early-in-file external edits before the final `1024` bytes that leave size, mtime, inode, and tail digest unchanged during `append_bytes()`.
- Large-file memory pressure from full `read_bytes()` in `backup_existing_file()` and `verify_backup_file()`, `preserve_unfinished_bytes()` silent `None` on disk-full `OSError`, and stage-file write `OSError` skipping unfinished preservation.
- Calling `append_bytes()` or `ensure_dir()` while already holding `writer.lock("write")` (no `lock_held` parameter), and exceptions raised inside `_on_commit(receipt)`.
