# Agreement & Write Guard (`sk8r.guard`)

## Summary

`sk8r.guard` verifies a repository's committed `sk8r.toml` policy and agreement file (default `AGENTS.md`), checks actor/model membership against active `[teammates]`, and evaluates target write paths against owner-managed files and `never_create` patterns.

The read-only, zero-dependency engine is available through `sk8r guard check` and the Python API. An AI-client truck can call it from a pre-write hook and use the structured `GuardDecision` to block a denied action. Other CLI commands do not automatically run this agreement check.

Passing `--model` checks membership. Passing `--path` checks the supplied project-relative path against policy. Callers checking a proposed agent write should supply both. The guard evaluates the path text. The code performing the write still needs to resolve the destination safely and enforce its own filesystem checks.

**Layout:** Package (`guard/`) split into data shapes (`models.py`), Git baseline verification (`baseline.py`), the `policy/` subpackage (`policy/loader.py`, `policy/paths.py`, `policy/evaluate.py`), and curated re-exports (`__init__.py`).

## Minimal runnable example

Run with `sk8r` installed (or `src` on `PYTHONPATH`) in a committed Git repository:

```python
from pathlib import Path
from sk8r.guard import check_guard

decision = check_guard(Path("."), model="gemini-4-neon", target_path="src/app.py")
print(decision.allowed, decision.code, decision.reason)
```

## Reading order & file guide

1. `models.py` — `AgentPolicy` and `GuardDecision` frozen dataclasses (`GUARD-D1`, `GUARD-D3`).
2. `baseline.py` *(high-stakes safety boundary)* — `locate_project_file()` refuses links and missing files, `read_project_file()` also reads the file, `read_committed_files()` gets the `HEAD` and staged versions of several files with one Git call, and `compare_with_commit()` compares them. `verify_committed_file()` does all three for one file. Uses `CoreGit`'s sanitized Git environment and empty hooks directory (`BASE_GIT_OVERRIDES`, `empty_hooks_dir()`, `sanitized_git_env()`) so inspecting `HEAD` and the index never executes repository hooks or filters (`GUARD-D1`).
3. `policy/loader.py` *(high-stakes safety boundary)* — `is_active_member()` and `load_agent_policy()`. Parses committed `sk8r.toml`, validates `[agents]`/`[teammates]` and `never_create` glob patterns, and verifies the agreement file (`GUARD-D1`).
4. `policy/paths.py` *(high-stakes safety boundary)* — `matches_glob_pattern()` and `evaluate_target_path()`. Evaluates relative paths segment by segment with `fnmatchcase` (case-folded on Windows, exact on POSIX, `**` matching zero or more whole segments so `*` never crosses `/`) and protects owner-managed files (`GUARD-D2`).
5. `policy/evaluate.py` — `check_guard()`. Composes policy loading, model authorization, and path evaluation into an actionable `GuardDecision` (`GUARD-D2`, `GUARD-D3`).
   - **Verify:** `test_guard_allows_listed_model_and_blocks_unlisted_naming_leads`, `test_guard_detects_missing_uncommitted_tampered_and_symlinked_policy`, `test_guard_blocks_owner_managed_and_never_create_paths`.

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `AgentPolicy` | `models.py` | GUARD-D1 |
| `GuardDecision` | `models.py` | GUARD-D3 |
| `format_leads` | `baseline.py` | GUARD-D3 |
| `CommittedFile` | `baseline.py` | GUARD-D4 |
| `ProjectFile` | `baseline.py` | GUARD-D4 |
| `read_committed_files` | `baseline.py` | GUARD-D4 |
| `locate_project_file` | `baseline.py` | GUARD-D1 |
| `read_project_file` | `baseline.py` | GUARD-D1 |
| `compare_with_commit` | `baseline.py` | GUARD-D1 |
| `verify_committed_file` | `baseline.py` | GUARD-D1 |
| `is_active_member` | `policy/loader.py` | GUARD-D1 |
| `load_agent_policy` | `policy/loader.py` | GUARD-D1 |
| `matches_glob_pattern` | `policy/paths.py` | GUARD-D2 |
| `evaluate_target_path` | `policy/paths.py` | GUARD-D2 |
| `check_guard` | `policy/evaluate.py` | GUARD-D2, GUARD-D3 |

## Conscious decisions

### GUARD-D1: Fail-closed verification against Git `HEAD` and index without running repo hooks

- **Where:** `baseline.py` (`verify_committed_file`), `policy/loader.py` (`load_agent_policy`), `models.py` (`AgentPolicy`).
- **Problem:** An agent could edit `sk8r.toml` or `AGENTS.md` on disk (or stage a change) to grant itself permissions, or point `agents.agreement` at a symlink outside the repository.
- **Chosen design:** Both `sk8r.toml` and `agents.agreement` (default `AGENTS.md`) must be regular files inside the project root with no symlinked components, committed in Git `HEAD`, with on-disk bytes (CRLF normalized to LF) and staged index bytes matching `HEAD`. Git commands run with `empty_hooks_dir()`, `BASE_GIT_OVERRIDES`, and `sanitized_git_env()`. `[agents]` must define `lead` or `leads` (never both or empty), and every lead must be an active `[teammates]` entry. `[Intent]` `[Tested: test_guard_detects_missing_uncommitted_tampered_and_symlinked_policy]`
- **Ruled out:** Reading `sk8r.toml` directly from disk without checking Git `HEAD`, or allowing uncommitted policy files to authorize writes.
- **Limits & failure modes:** Requires a Git repository with at least one commit containing `sk8r.toml` and the agreement file; non-Git folders fail closed with `no_git_baseline`.

### GUARD-D2: Owner-managed policy files and `never_create` path protection

- **Where:** `policy/paths.py` (`matches_glob_pattern`, `evaluate_target_path`), `policy/evaluate.py` (`check_guard`).
- **Problem:** Even an authorized teammate must not silently edit `sk8r.toml`, the project's agreement file, secret-like files matching `never_create`, or paths escaping the project root. Naive `fnmatchcase` on full paths also lets `*` cross `/` boundaries.
- **Chosen design:** When `target_path` is provided, `evaluate_target_path()` validates it via `validate_relative_path()`, blocks `sk8r.toml` and `policy.agreement` (case-insensitively on Windows) with `code="protected_path"`, and matches `never_create` patterns segment by segment using `fnmatch.fnmatchcase` (case-folded on Windows, exact on POSIX, with `**` matching zero or more whole path segments) returning `code="forbidden_path"`. `[Intent]` `[Tested: test_guard_blocks_owner_managed_and_never_create_paths]`
- **Ruled out:** Relying only on prompt instructions to keep agents away from policy and secret files.
- **Examples:** `*.pem` covers a file at the project root. `**/*.pem` also covers files in subdirectories. Use forward slashes in policy patterns on every platform.

### GUARD-D3: Actionable refusals naming project leads and next steps

- **Where:** `models.py` (`GuardDecision`), `policy/evaluate.py` (`check_guard`), `cli/commands/guard.py` (`cmd_guard_check`).
- **Problem:** Opaque refusals leave an unlisted or blocked agent stuck without knowing who owns the project or how to route a read-only proposal.
- **Chosen design:** Every `GuardDecision` carries `allowed`, `code`, `reason`, `leads`, `next_step`, `agreement_path`, and `target_path`. Unlisted models and protected-path denials explicitly name the active project lead(s) and direct the caller to send a read-only proposal or draft instead of writing. `[Intent]` `[Tested: test_guard_allows_listed_model_and_blocks_unlisted_naming_leads]` `[Tested: test_cli_guard_check_and_explicit_setup_mode]`
- **Ruled out:** Returning a bare boolean or generic permission error without routing information.

### GUARD-D4: One Git call for both files, never cached

- **Where:** `baseline.py` (`read_committed_files`), `policy/loader.py` (`load_agent_policy`).
- **Problem:** The guard runs before every write. Three Git calls for each of the two files took most of its own time, about 130 ms on Windows.
- **Chosen design:** One `git cat-file --batch` returns the committed and the staged bytes of `sk8r.toml` and the agreement file. The guard reads each file once, the agreement only after `sk8r.toml` has passed. It compares those bytes, and parses the same bytes. To ask for both files at once, it takes the agreement's name from `sk8r.toml` before the check, but trusts that name only after `sk8r.toml` has passed. The same call asks for `HEAD:` and `HEAD:./`; both name the same tree only at the top of the repository's working folder. Output that doesn't have the exact expected form counts as no baseline. `[Tested: test_one_git_call_checks_both_files]` `[Tested: test_line_endings_do_not_count_as_changes]` `[Tested: test_every_difference_from_the_commit_is_refused]` `[Tested: test_only_the_top_of_a_repository_with_a_commit_counts]` `[Tested: test_the_agreement_is_read_once_and_only_after_the_policy_passed]` `[Tested: test_unexpected_git_output_is_not_a_baseline]`
- **Ruled out:** Caching the answer, because the check is only worth something when it's fresh. Comparing hashes from `git rev-parse`, which is weaker than comparing bytes and needs another call when Git holds CRLF line endings.
- **Limits & failure modes:** An agreement file with a line break in its name has no baseline, because the names go to Git one per line.

### GUARD-D7: Every tool protects the guard files of all tools

- **Where:** `src/sk8r/trucks/_guard_files.py` (`GUARD_FILES`, `is_guard_file`, `is_same_file`), used by all four trucks.
- **Problem:** Each truck protected only its own files. In a project with several tools, Claude Code could edit `.codex/hooks.json` and switch off the guard for Codex.
- **Chosen design:** One list names the settings, hooks, plugins and sk8r skills of all four tools. It also covers `.codex/`, OpenCode's plugin folders and `opencode.json` at any depth. A hard link to a listed file counts as that file. The list applies whether or not the project uses that tool, because a new settings file can also change what a guard does. `[Tested: test_every_tool_protects_the_guard_files_of_all_tools]` `[Tested: test_every_tool_denies_hard_links_to_another_tools_guard_file]` `[Tested: test_other_files_beside_the_guard_files_stay_writable]` `[Tested: test_a_plain_file_named_like_a_tool_folder_blocks_nothing]`
- **Ruled out:** Importing the names from the four trucks, which loads all of them for every check and makes them import each other. A test compares the list with the trucks instead. `[Tested: test_shared_list_covers_every_file_the_tools_manage]`
- **Limits & failure modes:** An agent can't edit these files even when that is the task; the person makes the change. Settings outside the project aren't covered.
