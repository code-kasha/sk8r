# Core Project Facade (`sk8r.core.project`)

## Summary

Single composition root (`Project`) wiring `MessageCatalogue`, `SettingsStore`, `SafeFileWriter`, `UndoStore`, `SetupEngine`, `CoreConnection`, `Doctor`, `RecordsStore`, and lazy `CoreGit` discovery under one shared `project_root` and `state_dir`.

**Layout:** Single module (`project.py`).

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `Project` | `project.py` | PROJ-D1 |
| `Project.open` | `project.py` | PROJ-D1 |
| `Project.config_path` | `project.py` | PROJ-D1 |
| `Project.load_settings` | `project.py` | PROJ-D1 |
| `Project.inspect_settings` | `project.py` | PROJ-D1 |
| `Project.records` | `project.py` | PROJ-D1 |
| `Project.git` | `project.py` | PROJ-D1, Q1 |

## Conscious decisions

### PROJ-D1: Single shared composition root for core services

- **Where:** `project.py` (`Project`).
- **Problem:** Wiring `SafeFileWriter`, `UndoStore`, `SetupEngine`, `CoreConnection`, `Doctor`, and `RecordsStore` manually in every caller risks mismatched `state_dir`s, duplicate `MessageCatalogue` instances, or forgetting to attach `UndoStore.record_receipt` to `SafeFileWriter`.
- **Chosen design:** `Project` constructs one shared `MessageCatalogue`, `SettingsStore`, `SafeFileWriter`, `UndoStore` (automatically attached via `writer.add_preflight_callback` and `writer.add_commit_callback`), `SetupEngine`, `CoreConnection`, and `Doctor`, and exposes `Project.open()` (auto-detecting saved local setup via `has_saved_local_setup()` unless `local_mode` is explicitly given), `load_settings()`, read-only `inspect_settings()` (isolated `SettingsStore` clone using the same user defaults without mutating `catalogue`), `records()`, and lazy `git()` discovery. Sibling domain packages (such as `sk8r.handoff`, `sk8r.guard`, and `sk8r.workspace`) depend on `sk8r.core` rather than the reverse, keeping `sk8r.core` strictly acyclic. `[Intent]` `[Tested: test_project_facade_and_doctor_custom_state_dir_and_extension_messages]` `[Tested: test_core_does_not_import_sibling_application_packages]`
- **Ruled out:** Global process-wide singletons (break multi-project isolation and temporary-folder tests).
- **Limits & failure modes:** `git()` discovers the repository on demand and raises `NotAGitRepositoryError` if `project_root` is not inside a Git worktree.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `Project.git` | Discovers `CoreGit` lazily instead of in `__init__` | Projects may be opened or inspected by `Doctor` / `SetupEngine` before `git init` has been run |
