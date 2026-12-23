# Core Errors (`sk8r.core.errors`)

## Summary

Typed domain exception hierarchy rooted at `Sk8rError`, carrying optional `message_id` and structured `details` so callers can handle safety refusals without parsing error strings.

**Layout:** Single module (`errors.py`) — all exception classes fit on one screen and share one hierarchy.

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `Sk8rError` | `errors.py` | ERR-D1, Q1 |
| `UnsafePathError` | `errors.py` | ERR-D1 |
| `SymlinkRefusedError` | `errors.py` | ERR-D1 |
| `NonRegularFileError` | `errors.py` | ERR-D1 |
| `BackupError` | `errors.py` | ERR-D1 |
| `BackupVerificationError` | `errors.py` | ERR-D1 |
| `ConcurrentChangeError` | `errors.py` | ERR-D1 |
| `LockBusyError` | `errors.py` | ERR-D1 |
| `SettingsError` | `errors.py` | ERR-D1, Q1 |
| `SafetyLooseningError` | `errors.py` | ERR-D1 |
| `GitError` | `errors.py` | ERR-D1 |
| `GitOperationForbiddenError` | `errors.py` | ERR-D1 |
| `NotAGitRepositoryError` | `errors.py` | ERR-D1 |
| `RecordsError` | `errors.py` | ERR-D1 |
| `UndoError` | `errors.py` | ERR-D1 |
| `SetupError` | `errors.py` | ERR-D1 |
| `SetupDriftError` | `errors.py` | ERR-D1 |
| `ConfirmationRequiredError` | `errors.py` | ERR-D1 |
| `ExtensionError` | `errors.py` | ERR-D1 |
| `HandoffError` | `errors.py` | ERR-D1 |
| `HandoffNotFoundError` | `errors.py` | ERR-D1 |
| `WorkspaceError` | `errors.py` | ERR-D1 |

## Conscious decisions

### ERR-D1: Typed exception hierarchy rooted at `Sk8rError` with structured metadata

- **Where:** `errors.py`.
- **Problem:** Callers and tests need to distinguish safety refusals (symlink rejection, concurrent edits, safety loosening, forbidden Git commands, setup drift) from generic runtime failures without parsing human-readable error strings.
- **Chosen design:** Root every domain error at `Sk8rError(Exception)`, carrying optional `message_id: str | None` and `details: dict[str, object]`. Group related failures under intermediate parents (`UnsafePathError -> SymlinkRefusedError`, `BackupError -> BackupVerificationError`, `SettingsError -> SafetyLooseningError`, `GitError -> GitOperationForbiddenError / NotAGitRepositoryError`, `SetupError -> SetupDriftError`). `SettingsError` adds `problems: list[str]` so validation reports every config problem in one pass. `[Intent]` `[Tested: test_validation_catches_typos_bad_types_and_bad_toml_without_guessing]` `[Tested: test_concurrent_edit_create_and_replace_error_preserve_unfinished]`
- **Ruled out:** Raising built-in `ValueError`/`RuntimeError`/`OSError`, or encoding structured payloads only in formatted strings.
- **Limits & failure modes:** `Sk8rError.message_id` is not checked against `messages.toml` at raise time, and `SettingsError.__init__` accepts `problems` and `message_id` without a `details` parameter. `[Untested]`

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `Sk8rError` | `message_id` is not validated against `messages.toml` at raise time (`core.06j`, `core.06k`, `core.14b`, `core.15d` are absent from `messages.toml`), and `SettingsError` takes `problems` rather than `details` | Keeps `errors.py` decoupled from `MessageCatalogue`; callers check `catalogue.has(msg_id)` before calling `render()` |
