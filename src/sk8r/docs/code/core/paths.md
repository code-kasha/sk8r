# Core Paths (`sk8r.core.paths`)

## Summary

Portable path validation, symlink and Windows NTFS reparse-point refusal, project-root containment, and local-mode state directory resolution.

**Layout:** Single module (`paths.py`) clubbed into four uniform verb groups: `validate_*` (pure string checks), `is_*` (predicates), `assert_*` (safety guards), and `resolve_*` (path resolvers).

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `validate_relative_path` | `paths.py` | PATH-D1, Q1 |
| `validate_glob_pattern` | `paths.py` | PATH-D1, Q1 |
| `inspect_link_state` | `paths.py` | PATH-D1, Q2 |
| `is_link_or_reparse` | `paths.py` | PATH-D1, Q2 |
| `is_inside_worktree` | `paths.py` | PATH-D1, Q3 |
| `assert_no_links_within` | `paths.py` | PATH-D1, Q2 |
| `assert_safe_private_path` | `paths.py` | PATH-D1, Q2 |
| `ensure_private_dir` | `paths.py` | PATH-D1, Q2 |
| `resolve_project_path` | `paths.py` | PATH-D1 |
| `resolve_relative_posix` | `paths.py` | PATH-D1 |
| `resolve_state_dir` | `paths.py` | PATH-D1, Q3 |

## Conscious decisions

### PATH-D1: Uniform path validation, link/reparse refusal, and local-mode state isolation

- **Where:** `paths.py`.
- **Problem:** Path traversal (`..`), backslashes, NUL bytes, absolute/drive paths, `.git` targeting, symlinks, and Windows NTFS junctions can escape a project root or corrupt Git internals; in local mode, storing private state inside the project worktree risks leaking personal notes into tracked files.
- **Chosen design:**
  - `validate_relative_path()` enforces non-empty forward-slash relative paths with no `\x00`, `\`, leading `/`, Windows drive prefix, empty/`.`/`..` segments, or any `.git` segment in any letter case (`part.lower() == ".git"`, unless `allow_git_dir=True`). `validate_glob_pattern()` requires `**` to be a standalone segment.
  - `inspect_link_state()` distinguishes genuinely absent paths (`FileNotFoundError` -> `False`) from inaccessible paths (failing closed with `UnsafePathError`), and reports both POSIX symlinks and Windows `st_file_attributes & 0x0400` (`FILE_ATTRIBUTE_REPARSE_POINT`) via `os.lstat()`. `assert_safe_private_path()` and `ensure_private_dir()` centralize private-state link checks across `state_dir`, `backups`, `locks`, `undo`, and `unfinished` on both reads and writes, validating `state_dir` before any `Path.resolve()` so a symlinked state folder is never concealed.
  - `resolve_state_dir()` validates explicit `state_dir` and project-controlled `.git` / `.sk8r-state` paths before resolving, defaults to `<gitdir>/sk8r` (supporting both `.git/` directories and linked-worktree `.git` files via `gitdir:`), and falls back to `<project>/.sk8r-state` only when `local_mode=False`. When `local_mode=True`, it refuses any explicit `state_dir` or auto-discovered `gitdir:` landing inside the project worktree (`is_inside_worktree()`, which also treats any case-insensitive `.git` segment as outside the worktree) and refuses non-Git projects without an explicit external `state_dir`. `[Intent]` `[Tested: test_unsafe_paths_symlinks_junctions_and_local_mode_are_refused]` `[Tested: test_one_go_setup_drift_binding_local_mode_and_external_permission]` `[Tested: test_paths_case_insensitive_git_and_local_mode_gitdir_containment]` `[Tested: test_private_state_symlinks_and_inaccessible_path_fail_closed]`
- **Ruled out:** Calling `Path.resolve()` before checking for symlinks, or auto-creating `.sk8r-state/` inside a non-Git project in `local_mode=True`.
- **Limits & failure modes:** Pre-open checks cover ordinary symlinks and Windows reparse points as an accident-prevention guard, not an adversarial filesystem sandbox against all kernel TOCTOU races or hard-link aliases; `resolve_state_dir()` refuses a symlinked `.git` entry; `0x0400` treats any Windows reparse point as a link; malformed `.git` files fall through as non-Git. `[OS behavior]` `[Untested]`

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `validate_relative_path` | Rejects `.` segments, backslashes, drive prefixes, and any `.git` segment case-insensitively (unless `allow_git_dir=True`); `validate_glob_pattern` requires `**` as a whole segment | Enforces portable canonical relative POSIX paths, prevents case-insensitive `.GIT` bypasses, and keeps recursive glob boundaries unambiguous |
| Q2 | `is_link_or_reparse` | Checks both `path.is_symlink()` and Windows `st_file_attributes & 0x0400` via `os.lstat()` | Catches Windows NTFS directory junctions that `Path.is_symlink()` alone does not report |
| Q3 | `resolve_state_dir` | Parses `gitdir:` from `.git` files for linked worktrees; in `local_mode=True`, allows `.git` or external paths and refuses worktree paths | Keeps private local-mode state out of the working tree while supporting standard repos and linked worktrees |
