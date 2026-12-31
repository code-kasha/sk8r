# Core Git (`sk8r.core.git`)

## Summary

`sk8r.core.git` lets `sk8r` inspect a local Git repository (branch, status, recent commits, ahead/behind counts, committed file blobs) and make safe, path-scoped local commits.

It is intentionally **not** a general-purpose Git wrapper. Every repository it opens is treated as potentially untrusted: network commands, history rewrites, and branch mutations are rejected outright, and repository hooks, clean/smudge filters, external diff/merge drivers, and signing tools are neutralized before `git` runs.

**Layout:** Package (`git/`) divided by safety layer and operation — data shapes (`models.py`), process execution (`runner.py`), command/config policy (`guard.py`), read-only queries (`inspect.py`), path-scoped commits (`commit.py`), and the `CoreGit` facade (`repo.py`).

## Minimal runnable example

Run with `sk8r` installed (or `src` on `PYTHONPATH`) and Git available (uses a temporary folder only):

```python
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

from sk8r.core.git import CoreGit

with TemporaryDirectory() as folder:
    root = Path(folder)
    run(["git", "init", "--quiet"], cwd=root, check=True)
    (root / "trip.txt").write_text("Sunday\n", encoding="utf-8")

    repo = CoreGit.discover(root)
    status = repo.status()
    assert "trip.txt" in status.untracked
    assert not status.staged
    assert not repo.has_commits()
    print("The itinerary is still untracked.")
```

## Reading order & file guide

Read the six implementation files in this order:

1. `models.py` — Pure frozen dataclasses (`RepoInfo`, `StatusEntry`, `RepoStatus`, `CommitInfo`). Safe to extend with new read-only metadata fields; contains no subprocess or I/O logic.
2. `runner.py` — Subprocess mechanics: `empty_hooks_dir()`, allowlist-based `sanitized_git_env()`, hardened `probe_safe_host_config()` / `host_config_args()`, `exec_git_raw()`, and `config_fingerprint()`. `exec_git_raw()` starts Git by the full path from [`find_program()`](programs.md) (`PROG-D1`), so callers pass the project and leave out the program name. Keep `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=os.devnull`, and the `[include` no-cache bypass intact (`GIT-D3`, `GIT-D4`).
3. `guard.py` *(high-stakes safety policy)* — `BASE_GIT_OVERRIDES`, `validate_ref_name()`, strict per-subcommand flag allowlist `check_command_allowed()`, `parse_dynamic_overrides()`, and `extract_local_safe_keys()`.
   - **Invariants:** Subcommands and their flags are strictly allow-listed (never a deny-list); network, history-rewrite, output-writing, and config-write flags/commands stay blocked; all discovered `filter.*`, `diff.*`, `merge.*`, and `gpg.*` hooks/programs are neutralized (`GIT-D2`, `GIT-D3`).
   - **Safe edit boundaries:** Adding a new read-only subcommand or extra neutralization key is safe when paired with tests; never loosen `commit`, `branch`, `diff`, `log`, or `config` flag allowlists.
   - **Verify:** `test_forbidden_operations_and_non_repos_are_rejected`, `test_repo_hooks_filters_and_gpg_never_execute`.
4. `inspect.py` — Read-only repository queries (`has_commits`, `head_commit`, `current_branch`, `local_branches`, `ls_files`, `repo_status`, `read_blob`, `ahead_behind`, `recent_commits`). Safe to add new read-only inspection helpers; always validate refs via `validate_ref_name()` and cap blob reads via `cat-file -s` before `cat-file -p` (`GIT-D6`).
5. `commit.py` *(high-stakes mutation engine)* — `commit_changes()` for full or path-scoped local commits.
   - **Invariants:** Always passes `--literal-pathspecs`, `--no-verify`, and `--no-gpg-sign`; path-scoped commits roll back failed `git add -N` entries via lock-safe `git rm --cached --quiet` without sweeping or overwriting unrelated staged work (`GIT-D5`).
   - **Safe edit boundaries:** Adjusting commit-message validation or path deduplication is safe; do not replace `commit --only` with plain `git add` + `git commit` or move `git add -N` inside rollback without lockfile protection.
   - **Verify:** `test_path_limited_commit_preserves_partially_staged_unrelated_files`, `test_failed_path_commit_rolls_back_without_discarding_staging`.
6. `repo.py` — `CoreGit`, the public facade combining discovery (`CoreGit.discover`), guarded command execution (`CoreGit.run`, `_repo_config_state`), read queries (`ls_files`, `status`, etc.), and commits.

External callers import the public API (`CoreGit`, `RepoInfo`, `StatusEntry`, `RepoStatus`, `CommitInfo`) from `sk8r.core.git` (`__init__.py`).

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `RepoInfo` | `models.py` | GIT-D1, GIT-D7 |
| `StatusEntry` | `models.py` | GIT-D1, Q6 |
| `RepoStatus` | `models.py` | GIT-D1, Q6 |
| `CommitInfo` | `models.py` | GIT-D1, Q8 |
| `empty_hooks_dir` | `runner.py` | GIT-D3, Q1 |
| `sanitized_git_env` | `runner.py` | GIT-D3 |
| `probe_safe_host_config` | `runner.py` | GIT-D3 |
| `host_config_args` | `runner.py` | GIT-D3 |
| `exec_git_raw` | `runner.py` | GIT-D1, GIT-D3 |
| `config_fingerprint` | `runner.py` | GIT-D4, Q3 |
| `BASE_GIT_OVERRIDES` | `guard.py` | GIT-D3, Q2 |
| `validate_ref_name` | `guard.py` | GIT-D6 |
| `check_command_allowed` | `guard.py` | GIT-D2 |
| `parse_dynamic_overrides` | `guard.py` | GIT-D3, Q4 |
| `extract_local_safe_keys` | `guard.py` | GIT-D3 |
| `has_commits` | `inspect.py` | Q8 |
| `head_commit` | `inspect.py` | GIT-D1 |
| `current_branch` | `inspect.py` | Q5 |
| `local_branches` | `inspect.py` | GIT-D2 |
| `ls_files` | `inspect.py` | GIT-D2 |
| `repo_status` | `inspect.py` | Q6 |
| `read_blob` | `inspect.py` | GIT-D6 |
| `ahead_behind` | `inspect.py` | GIT-D6, Q7 |
| `recent_commits` | `inspect.py` | GIT-D6, Q8 |
| `commit_changes` | `commit.py` | GIT-D2, GIT-D5, Q9 |
| `CoreGit` | `repo.py` | GIT-D1, GIT-D4 |
| `CoreGit.discover` | `repo.py` | GIT-D3, GIT-D7, Q2 |
| `CoreGit.run` | `repo.py` | GIT-D2, GIT-D3 |
| `CoreGit.has_commits` | `repo.py` | Q8 |
| `CoreGit.head_commit` | `repo.py` | GIT-D1 |
| `CoreGit.current_branch` | `repo.py` | Q5 |
| `CoreGit.local_branches` | `repo.py` | GIT-D2 |
| `CoreGit.ls_files` | `repo.py` | GIT-D2 |
| `CoreGit.status` | `repo.py` | Q6 |
| `CoreGit.read_blob` | `repo.py` | GIT-D6 |
| `CoreGit.ahead_behind` | `repo.py` | GIT-D6, Q7 |
| `CoreGit.recent_commits` | `repo.py` | GIT-D6, Q8 |
| `CoreGit.commit` | `repo.py` | GIT-D2, GIT-D5 |
| `CoreGit.history_paths` | `repo.py` | GIT-D8 |
| `history_paths` | `inspect.py` | GIT-D8 |
| `CoreGit._repo_config_state` | `repo.py` | GIT-D3, GIT-D4, Q3, Q4 |

## Conscious decisions

### GIT-D1: Six files by safety layer and operation instead of a monolith

- **Where:** `models.py`, `runner.py`, `guard.py`, `inspect.py`, `commit.py`, `repo.py`, `__init__.py`.
- **Problem:** Placing process execution, security policy, dataclasses, and repository operations in one file obscures safety boundaries and risks breaching the repository's file-size limit; splitting to one file per symbol scatters closely coupled code across many small tabs.
- **Chosen design:** Organize into six single-responsibility modules — data shapes (`models.py`), OS subprocess mechanics (`runner.py`), command/config safety policy (`guard.py`), read-only queries (`inspect.py`), path-scoped commits (`commit.py`), and the `CoreGit` facade (`repo.py`) — with `__init__.py` re-exporting only the public types. `[Intent]`
- **Ruled out:** One-file-per-symbol layouts (`dataclasses/`, `functions/`), which separate tightly paired types (`RepoStatus` and `StatusEntry`) and add boilerplate imports without isolating a distinct failure boundary.
- **Limits & failure modes:** Changes that span policy and orchestration (for example, permitting a new read-only subcommand) require touching both `guard.py` and `repo.py`; internal imports from submodules bypass `__init__.py`.
- **Reconsider if:** Any of the six modules approaches the repository file-size ceiling or takes on a second unrelated responsibility.

### GIT-D2: Strict subcommand allow-list and narrow flag/config gates

- **Where:** `guard.py` (`check_command_allowed`), `repo.py` (`CoreGit.run`).
- **Handoff visibility:** The exact `ls-files --with-tree=HEAD` option includes paths still in the current commit after a staged removal. No arbitrary tree argument is accepted.
- **Problem:** A bug or an AI caller invoking `CoreGit.run()` could run `push`, `pull`, `fetch`, `merge`, `rebase`, `reset --hard`, `branch -D`, `commit --amend`, or `git config` writes — destroying work, rewriting history, mutating repo configuration, or making network calls.
- **Chosen design:** Gate every `CoreGit.run()` call through `check_command_allowed()`, which restricts `args[0]` to a fixed local read/commit allow-list (`rev-parse`, `status`, `branch`, `cat-file`, `rev-list`, `log`, `diff`, `ls-files`, `config`, `add`, `commit`) and enforces strict per-subcommand flag allowlists before `--` (skipping the value token after `commit -m` and `config --get-regexp`). Abbreviated or unlisted flags (`--amen`, `--reuse-message=`, `diff --output=...`, `log --output=...`, `-C`), `branch` without `--list`, and `config` without both `--name-only` and `--get-regexp` are rejected. `CoreGit.run()`'s `extra_config` parameter accepts only `user.name` and `user.email`, and every invocation passes `--literal-pathspecs`. `[Intent]` `[Tested: test_forbidden_operations_and_non_repos_are_rejected]` `[Tested: test_literal_pathspecs_worktree_config_filters_and_safe_host_probe]`
- **Ruled out:** A deny-list of dangerous subcommands or flags. Git ships many porcelain/plumbing flags and accepts unambiguous abbreviations; a deny-list inevitably misses forms like `--amen` or `--output=...`.
- **Evidence:** `test_forbidden_operations_and_non_repos_are_rejected` confirms `push`, `pull`, `fetch`, `merge`, `rebase`, `reset --hard`, `branch -D`, `commit --amend`, `commit --amen`, `commit --reuse-message=HEAD`, `diff --output=...`, `log --output=...`, `status -C ..`, and `config user.name` all raise `GitOperationForbiddenError`. `[Tested: test_forbidden_operations_and_non_repos_are_rejected]`
- **Limits & failure modes:** Because `add` is allow-listed (`-N` / `--intent-to-add`) for `commit_changes()`, a direct caller of `CoreGit.run("add", "-N", ...)` can still mark untracked files intent-to-add outside `CoreGit.commit()`. `[Untested]`

### GIT-D3: Defense-in-depth neutralization of repo hooks, filters, diff/merge drivers, and signing

- **Where:** `runner.py` (`sanitized_git_env`, `empty_hooks_dir`, `probe_safe_host_config`, `host_config_args`), `guard.py` (`BASE_GIT_OVERRIDES`, `parse_dynamic_overrides`, `extract_local_safe_keys`), `repo.py` (`CoreGit.discover`, `CoreGit.run`, `CoreGit._repo_config_state`).
- **Problem:** Running `git status`, `git rev-parse`, `git diff`, or `git commit` inside an untrusted repository can execute arbitrary commands hidden in `.git/hooks/`, clean/smudge/process filters, `diff.*.textconv`/`command`, `merge.*.driver`, `core.fsmonitor`, `core.editor`, `core.pager`, `core.sshCommand`, `credential.helper`, or `gpg.program` / `gpg.*.program`, or inherit dangerous environment variables.
- **Chosen design:** Stack four independent controls on Git invocations:
  1. `sanitized_git_env()` builds a clean environment from an explicit allowlist (OS essentials + `XDG_CONFIG_HOME`, excluding all inherited `GIT_*` overrides and dynamic-linker variables), sets `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=os.devnull`, `GIT_TERMINAL_PROMPT=0`, `GIT_OPTIONAL_LOCKS=0`, `GIT_ALLOW_PROTOCOL=""`, `GIT_LFS_SKIP_SMUDGE=1`, `GCM_INTERACTIVE=never`, `GIT_ASKPASS=""`, and `SSH_ASKPASS=""`. Separately, `probe_safe_host_config()` runs a hardened `git config --includes --null --get-regexp` from `empty_hooks_dir()` (with `GIT_CEILING_DIRECTORIES` set so no repo-local config is read) to read only six safe host keys (`user.name`, `user.email`, `core.autocrlf`, `core.eol`, `safe.directory`, `core.longpaths`), cached per `CoreGit` instance and passed via `-c` whenever not overridden by repo-local config (`extract_local_safe_keys()`). `[Git behavior: git(1), git-config(1)]`
  2. `empty_hooks_dir()` creates a process-scoped temporary directory (`sk8r-nohooks-*`) stored as a module singleton, re-checks on every call that it still exists and is empty (recreating it if missing or populated), and registers `shutil.rmtree(..., ignore_errors=True)` via `atexit`. Passing `-c core.hooksPath=<empty_dir>` disables *all* repository hooks — including `post-commit` and `reference-transaction` — independently of `--no-verify`. `[Git behavior: githooks(5), git-commit(1); Git 2.15+ baseline, reference-transaction Git 2.28+]`
  3. `BASE_GIT_OVERRIDES` disables `core.fsmonitor`, `core.pager`, `core.editor`, `core.sshCommand`, `core.askPass`, `credential.helper`, `diff.external`, `gpg.program`, `commit.gpgsign`, `tag.gpgsign`, and `protocol.allow=never`. Both `CoreGit.discover()` and `CoreGit.run()` reuse `BASE_GIT_OVERRIDES` alongside `core.hooksPath`.
  4. `_repo_config_state()` queries `git --git-dir <git_dir> config --includes --name-only --get-regexp` (without `--local`, so `config.worktree` is included while `GIT_CONFIG_NOSYSTEM=1`/`GIT_CONFIG_GLOBAL=os.devnull` exclude host configs) and `parse_dynamic_overrides()` appends `-c` overrides clearing each discovered filter's `clean`/`smudge`/`process`, setting `filter.<name>.required=false`, clearing `diff.*.textconv`, `diff.*.command`, and `merge.*.driver`, and setting `gpg.*.program=false`. `[Intent]` `[Tested: test_repo_hooks_filters_and_gpg_never_execute]` `[Tested: test_literal_pathspecs_worktree_config_filters_and_safe_host_probe]`
- **Ruled out:**
  - Relying on `--no-verify` alone: `git-commit(1)` limits `--no-verify` to `pre-commit` and `commit-msg`, leaving `post-commit`, filters, `fsmonitor`, and GPG active. `[Git behavior: git-commit(1), githooks(5)]`
  - Setting `core.hooksPath` to `os.devnull` or a nonexistent path: `os.devnull` is a device node (`NUL` on Windows) rather than a directory, and nonexistent-path handling varies across Git versions and platforms; a guaranteed-empty temp directory is unambiguous everywhere. `[OS behavior]`
- **Evidence:** `test_repo_hooks_filters_and_gpg_never_execute` installs executable `pre-commit` and `post-commit` hooks (proving `core.hooksPath` independently of `--no-verify`), a `required = true` clean/smudge filter, and `gpg.program` + `commit.gpgsign = true`, commits a file, and asserts none of the payloads executed. `[Tested: test_repo_hooks_filters_and_gpg_never_execute]`
- **Limits & failure modes:**
  - Hard process termination (`SIGKILL` / `TerminateProcess`) bypasses `atexit`, leaving the empty `sk8r-nohooks-*` directory in the OS temp folder. `[OS behavior]` `[Untested]`
  - `GIT_CONFIG_GLOBAL` was introduced in Git 2.32; on older Git 2.15–2.31 installations, `~/.gitconfig` is not suppressed by the env var (though explicit `-c` overrides in `BASE_GIT_OVERRIDES` and `core.hooksPath` still take precedence over global config). `[Git behavior: git(1) 2.32+]` `[Untested]`
  - Executable config keys outside `BASE_GIT_OVERRIDES` and `^(filter\.|diff\.|merge\.|gpg\.)` are not dynamically neutralized unless added to `guard.py`.

### GIT-D4: Config fingerprinting with `(st_mtime_ns, st_size)` and no-cache fallback on `[include`

- **Where:** `runner.py` (`config_fingerprint`), `repo.py` (`CoreGit._repo_config_state`).
- **Problem:** Spawning `git config --includes --name-only --get-regexp ...` before every Git call adds subprocess overhead, yet caching dynamic overrides indefinitely would miss newly added filters or drivers in `.git/config`, `.git/config.worktree`, or an included file.
- **Chosen design:** `config_fingerprint()` stats `common_dir/config` and `git_dir/config.worktree`, reads the full raw bytes of each existing file via `read_bytes()`, and performs a case-insensitive `b"[include"` substring scan (catching both `[include]` and `[includeIf ...]`). If `b"[include"` appears, it returns `None` and `_repo_config_state()` skips the cache and queries Git live; otherwise it returns the raw tuple of `(st.st_mtime_ns, st.st_size)` pairs (or `None` for a missing file) for per-`CoreGit`-instance cache comparison (no hashing). `[Intent]` `[Tested: test_included_config_change_bypasses_override_cache]`
- **Ruled out:**
  - Re-implementing Git's `[include]` / `[includeIf]` path and condition resolution in Python: relative paths, tilde expansion, nested includes, and branch/directory conditions are easy to get subtly wrong.
  - Hashing full config file contents into a digest: raw `(st_mtime_ns, st_size)` tuple comparison avoids hashing while keeping cache keys minimal.
- **Evidence:** `test_included_config_change_bypasses_override_cache` adds a filter to an `[include]`d config file *after* an initial call on the same `CoreGit` instance and proves the newly added filter is still neutralized on the next commit. `[Tested: test_included_config_change_bypasses_override_cache]`
- **Limits & failure modes:**
  - A same-size modification within the same filesystem mtime tick produces the same `(st_mtime_ns, st_size)` tuple and can hit a stale per-instance cache; this same-size/same-tick limitation is accepted. `[OS behavior]` `[Untested]`
  - `config_fingerprint()` reads the full config file via `read_bytes()` on every call to detect `[include`; the cache avoids spawning an extra `git config` subprocess, not reading the local config file.
  - A literal `[include` inside a comment or value disables caching unnecessarily (safe false positive — slower, never less safe).

### GIT-D5: Path-limited commits using `--literal-pathspecs`, `git add -N`, `commit --only`, and lock-safe rollback

- **Where:** `commit.py` (`commit_changes`), `repo.py` (`CoreGit.commit`, `CoreGit._unstage_intent_to_add`).
- **Problem:** A user may have unrelated files partially staged when `sk8r` needs to commit specific paths, including brand-new untracked files, filenames containing glob metacharacters (`[ab].txt`), or deleted tracked files. Normal `git add` + `git commit` sweeps up unrelated staged work, whereas `git commit --only -- <paths>` rejects untracked paths not yet in the index, and overwriting `.git/index` directly on failure can destroy concurrent staging.
- **Chosen design:**
  - Validate and deduplicate `paths` with `validate_relative_path()` while preserving order, and pass `--literal-pathspecs` on every Git call so metacharacters like `[ab].txt` are treated literally.
  - Classify each path via `git ls-files -z`, filesystem existence, and `git cat-file -e HEAD:<path>` (so deleted tracked files can be committed while nonexistent typos raise `GitError`).
  - Run `git add -N -- <untracked>` (intent-to-add, empty content) outside `try:`, then run `git commit --no-verify --no-gpg-sign --only -m <message> -- <clean_paths>` inside `try:`.
  - On `(GitError, OSError)` from `commit --only`, perform lock-safe rollback via `git --literal-pathspecs rm --cached --quiet -- <untracked>` so concurrent staging in `.git/index` is never overwritten. `[Intent]` `[Tested: test_path_limited_commit_preserves_partially_staged_unrelated_files]` `[Tested: test_failed_path_commit_rolls_back_without_discarding_staging]`
- **Ruled out:**
  - `git add <paths>` + `git commit`: commits unrelated staged changes.
  - Direct `.git/index` byte overwrites on rollback: races with concurrent Git processes and can discard unrelated staging. `[Intent]`
- **Evidence:** `test_path_limited_commit_preserves_partially_staged_unrelated_files` verifies unrelated staged and unstaged changes remain intact after a path-limited commit; `test_failed_path_commit_rolls_back_without_discarding_staging` verifies failed commits unstage only newly added intent-to-add paths while preserving existing staging, and `test_literal_pathspecs_worktree_config_filters_and_safe_host_probe` verifies `--literal-pathspecs`, `config.worktree` filter neutralization, and safe host config probing. `[Tested: test_path_limited_commit_preserves_partially_staged_unrelated_files]` `[Tested: test_failed_path_commit_rolls_back_without_discarding_staging]` `[Tested: test_literal_pathspecs_worktree_config_filters_and_safe_host_probe]`
- **Limits & failure modes:**
  - Rollback is best-effort on `(GitError, OSError)` (not `KeyboardInterrupt` or other `BaseException`); `rm --cached` uses Git's own `.git/index.lock` and silently swallows rollback errors before re-raising the original commit failure. `[Untested]`

### GIT-D6: Pre-flight blob size check and strict ref-name / path validation

- **Where:** `guard.py` (`validate_ref_name`), `repo.py` (`CoreGit.read_blob`, `CoreGit.ahead_behind`, `CoreGit.recent_commits`).
- **Problem:** A ref starting with `-` can be parsed by Git as an option flag; a ref with `\n`, `\r`, or `\x00` can corrupt line-oriented inputs; and streaming a huge committed file directly with `git cat-file -p` buffers the entire blob in memory before Python can reject it.
- **Chosen design:** `validate_ref_name()` rejects blank strings, `\n`, `\r`, `\x00`, and leading `-`. `read_blob()` validates both `ref` and `relative_path` (`validate_relative_path()`), queries `git cat-file -s <ref>:<path>` first, and rejects blobs larger than `max_bytes` (default `262144`) before calling `git cat-file -p`. `[Intent]` `[Tested: test_worktree_and_blob_guards]`
- **Ruled out:** Reading `cat-file -p` directly and truncating in Python, which still allocates the full blob in memory inside `subprocess.run(capture_output=True)`.
- **Evidence:** `test_worktree_and_blob_guards` verifies `read_blob()` raises `GitError` when a blob exceeds `max_bytes` and when `ref` contains a newline (`"HEAD\nmain"`). `[Tested: test_worktree_and_blob_guards]`
- **Limits & failure modes:** `validate_ref_name()` checks injection boundaries rather than Git's full `git-check-ref-format(1)` grammar; `read_blob()` uses two subprocesses (`cat-file -s` then `cat-file -p`), so a concurrent move of a mutable ref like `HEAD` between calls can read a different object than the one measured. `[Untested]`

### GIT-D7: Rejecting bare repositories and separating `git_dir` from `common_dir` via `rev-parse`

Discovery and Guard request Git diagnostics in the C locale to recognize dubious ownership consistently.
Discovery raises `GitError` so Doctor reports a broken Git check without suggesting `git init`.
Only the person decides whether to trust the repository. sk8r never adds an exception.

- **Where:** `models.py` (`RepoInfo`), `repo.py` (`CoreGit.discover`).
- **Problem:** Bare repositories have no working tree for local edits or commits, while linked Git worktrees have a `.git` *file* (not a directory) and separate per-worktree state (`index`, `config.worktree`, `HEAD`) in `git_dir` from shared repository state (`config`, objects, refs) in `common_dir`.
- **Chosen design:** `CoreGit.discover()` checks that `start_path` exists and is a directory, then runs `git rev-parse --is-bare-repository --show-toplevel --git-dir --git-common-dir` (with `sanitized_git_env()`, `core.hooksPath`, and `BASE_GIT_OVERRIDES`). On a nonzero exit it runs a follow-up `rev-parse --is-bare-repository` to distinguish bare repos (`core.10e`) from non-repos (`core.07`). Relative paths are resolved against `folder`, and `RepoInfo` records `root`, `git_dir`, `common_dir`, and `is_worktree=(git_dir != common_dir)`. `[Intent]` `[Git behavior: git-rev-parse(1), git-worktree(1)]` `[Tested: test_forbidden_operations_and_non_repos_are_rejected]` `[Tested: test_worktree_and_blob_guards]`
- **Ruled out:** Walking parent directories for a `.git` folder in Python, which fails on linked worktrees (`.git` file) and does not reliably distinguish bare repositories.
- **Evidence:** `test_forbidden_operations_and_non_repos_are_rejected` verifies plain folders and bare repos raise `NotAGitRepositoryError`; `test_worktree_and_blob_guards` verifies linked worktree discovery (`is_worktree is True`), branch inspection, commits, and `ahead_behind()`. `[Tested: test_forbidden_operations_and_non_repos_are_rejected]` `[Tested: test_worktree_and_blob_guards]`
- **Limits & failure modes:** Non-UTF-8 path bytes in `rev-parse` stdout trigger `UnicodeDecodeError` (`errors="strict"`) rather than `GitError`. `[Untested]`

### GIT-D8: List every path in earlier commits with `git log`

- **Where:** `inspect.py` (`history_paths`), `guard.py` (`check_command_allowed`).
- **Problem:** Doctor needs the names of files that were committed once and removed later, on any branch.
- **Chosen design:** One `git log --name-only -z` over `--branches`, `--tags`, `--remotes` and `HEAD`. `--root` includes the first commit even when `log.showRoot` is off. `-c` names files that differ from every parent of a merge, which covers a file added in the merge itself; the other files are already listed by the parents' own commits. The `log` allow-list gains only `--branches`, `--tags`, `--remotes`, `--root`, `--no-renames`, `-c` and `-z`, which select commits or format the list. None of them write files or run programs. `[Intent]` `[Tested: test_doctor_reports_missed_names_unignored_files_and_earlier_commits]` `[Tested: test_history_flags_are_allowed_only_for_log]`
- **Ruled out:** `-m`, which lists every file of a merge once per parent and is much larger on repositories with many merges.
- **Limits & failure modes:** A very large history can reach the Git timeout, which raises `GitError`.

## Subtle invariants & Git quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `empty_hooks_dir` | Re-checks `is_dir()` and emptiness on every call, recreating the temp folder if deleted or populated | Prevents a temp-folder cleanup sweep or external write from silently breaking `core.hooksPath` during a long-lived process |
| Q2 | `CoreGit.discover` | Reuses `BASE_GIT_OVERRIDES` alongside `core.hooksPath`, and runs a follow-up `rev-parse --is-bare-repository` on probe failure | Keeps discovery and `run()` on one static override list; `--show-toplevel` exits nonzero inside bare repos, so the follow-up probe distinguishes bare repos from non-repos |
| Q3 | `config_fingerprint` | Calls `read_bytes()` on the full config file every time for the `b"[include"` scan, then returns raw `(st_mtime_ns, st_size)` tuples | Guarantees `[include]` / `[includeIf ...]` changes bypass caching while avoiding hashing and skipping the extra `git config` subprocess on cache hits |
| Q4 | `parse_dynamic_overrides` | Extracts filter names via `".".join(parts[1:-1])` and emits `filter.<name>.required=false` alongside empty `clean`/`smudge`/`process` | Preserves dotted filter subsection names and prevents Git from aborting when a neutralized filter had `required = true` |
| Q5 | `CoreGit.current_branch` | Falls back from `rev-parse --abbrev-ref HEAD` to `rev-parse --symbolic-full-name HEAD` | On an unborn branch (zero commits), `--abbrev-ref HEAD` exits nonzero while `--symbolic-full-name HEAD` still reports `refs/heads/<branch>` |
| Q6 | `CoreGit.status` | Parses `status --porcelain=v1 -z -uall` on NUL bytes with `surrogateescape` and skips the next token when `xy[0] in ("R", "C")` | `-z` avoids C-quoting ambiguity; rename and copy records emit two NUL-terminated paths (new path then original path) |
| Q7 | `CoreGit.ahead_behind` | Swaps `rev-list --left-right --count base...head` columns to return `(int(parts[1]), int(parts[0]))` | Git prints `<left-only> <right-only>` (`<behind> <ahead>`), whereas the Python API contract returns `(ahead, behind)` |
| Q8 | `CoreGit.recent_commits` | Short-circuits on `not self.has_commits()`, clamps `limit` with `max(1, limit)`, and uses `\x1f` / `\x1e` format delimiters | `git log HEAD` fails on unborn repos; ASCII unit/record separators avoid splitting on pipes, tabs, or newlines in commit subjects |
| Q9 | `commit_changes` | Checks `cat-file -e HEAD:<rel>` for paths absent from both `ls-files` and disk, and deduplicates paths with `dict.fromkeys` | Permits committing tracked file deletions while rejecting typos, and preserves caller path order without passing duplicate pathspecs to `add -N` or `commit --only` |

## Verification & honest gaps

**Proven in `tests/test_git.py`:**

- `test_repo_hooks_filters_and_gpg_never_execute` — `pre-commit` and `post-commit` hooks (proving `core.hooksPath` independently of `--no-verify`), `required = true` clean/smudge filters, and `gpg.program` / `commit.gpgsign` never run during a commit.
- `test_forbidden_operations_and_non_repos_are_rejected` — non-repos and bare repos raise `NotAGitRepositoryError`; network commands, history rewrites, `branch -D`, `commit --amend`, and `config` edits raise `GitOperationForbiddenError`.
- `test_path_limited_commit_preserves_partially_staged_unrelated_files` — path-scoped commits leave unrelated staged and unstaged changes untouched in both index and worktree.
- `test_failed_path_commit_rolls_back_without_discarding_staging` — a failed path-scoped commit rolls back only intent-to-add paths via `git rm --cached` while preserving unrelated staged files.
- `test_literal_pathspecs_worktree_config_filters_and_safe_host_probe` — verifies `--literal-pathspecs`, `config.worktree` filter neutralization, `ls_files()`, and safe global config probing.
- `test_included_config_change_bypasses_override_cache` — adding a filter to an `[include]`d config file after an earlier call on the same `CoreGit` instance is still neutralized on the next commit.
- `test_worktree_and_blob_guards` — linked worktree discovery, commits, `ahead_behind()`, `read_blob()` size cap, and newline ref rejection.

**Remaining untested or best-effort edges:**

- Concurrent `index.lock` contention during `commit_changes()` rollback (`git add -N` outside `try:`, no lockfile guard on `write_bytes()`/`unlink()`, `OSError` swallowed, `BaseException` not caught).
- Hard process termination (`SIGKILL` / `TerminateProcess`) leaving `sk8r-nohooks-*` temp directories behind because `atexit` does not run.
- Same-size, same-tick edits to `.git/config` on coarse-mtime filesystems hitting a stale per-instance override cache.
- Git 2.15–2.31 installations where `GIT_CONFIG_GLOBAL` is not recognized (pre-2.32).
- Non-UTF-8 repository paths during `CoreGit.discover()` (`errors="strict"`).
- Direct `CoreGit.run("add", ...)` usage, combined short-flag forms on `branch`, and the `exec_git_raw()` timeout error path.
