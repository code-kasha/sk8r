# Agreement & Write Guard (`sk8r.guard`)

## Summary

`sk8r.guard` verifies a repository's committed `sk8r.toml` policy and agreement file (default `AGENTS.md`), checks actor/model membership against active `[teammates]`, and evaluates target write paths against owner-managed files and `never_create` patterns.

The read-only, zero-dependency engine is available through `sk8r guard check` and the Python API. An AI-client truck can call it from a pre-write hook and use the structured `GuardDecision` to block a denied action. Other CLI commands do not automatically run this agreement check.

Passing `--model` checks membership. Passing `--path` checks the supplied project-relative path against policy. Callers checking a proposed agent write should supply both. The guard evaluates the path text. The code performing the write still needs to resolve the destination safely and enforce its own filesystem checks.

**Layout:** Package (`guard/`) split into data shapes (`models.py`), Git baseline verification (`baseline.py`), the `policy/` subpackage (`policy/loader.py`, `policy/paths.py`, `policy/evaluate.py`), the client-independent command guard (`commands/tokens.py`, `commands/token_helpers.py`, `commands/cmd_parse.py`, `commands/statements.py`, `commands/context.py`, `commands/expand.py`, `commands/collect.py`, `commands/blocks.py`, `commands/child_env.py`, `commands/empty_values.py`, `commands/script_values.py`, `commands/resolve.py`, `commands/decisions.py`, `commands/nested.py`, `commands/targets.py`, `commands/handlers.py`, `commands/wrappers.py`, `commands/safe_text.py`, `commands/sk8r_text.py`, `commands/find_handler.py`, `commands/git_handler.py`, `commands/git_pathspec.py`, `commands/git_glob.py`, `commands/git_env.py`, `commands/git_exec.py`, `commands/ps_handlers.py`, `commands/risk.py`, `commands/evaluate.py`), rule-file watch (`watch.py`), and curated re-exports (`__init__.py`).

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
3. `policy/loader.py` *(high-stakes safety boundary)* — `is_active_member()` and `load_agent_policy()`. Parses committed `sk8r.toml`, has `[agents]`, `[teammates]` and the `never_create` patterns checked by [the shared policy check](core/settings.md#set-d6-one-check-of-the-agent-policy-with-fixed-repair-text), and verifies the agreement file (`GUARD-D1`).
4. `policy/paths.py` *(high-stakes safety boundary)* — `matches_glob_pattern()` and `evaluate_target_path()`. Evaluates relative paths segment by segment with `fnmatchcase` (case-folded on Windows, exact on POSIX, `**` matching zero or more whole segments so `*` never crosses `/`) and protects owner-managed files (`GUARD-D2`).
5. `policy/evaluate.py` — `check_guard()`. Composes policy loading, model authorization, and path evaluation into an actionable `GuardDecision` (`GUARD-D2`, `GUARD-D3`).
   - **Verify:** `test_guard_allows_listed_model_and_blocks_unlisted_naming_leads`, `test_guard_detects_missing_uncommitted_tampered_and_symlinked_policy`, `test_guard_blocks_owner_managed_and_never_create_paths`.

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `AgentPolicy` | `models.py` | GUARD-D1 |
| `GuardDecision` | `models.py` | GUARD-D3 |
| `GuardDecision.policy_step` | `models.py` | GUARD-D3 |
| `format_leads` | `baseline.py` | GUARD-D3 |
| `CommittedFile` | `baseline.py` | GUARD-D4 |
| `ProjectFile` | `baseline.py` | GUARD-D4 |
| `read_committed_files` | `baseline.py` | GUARD-D4 |
| `locate_project_file` | `baseline.py` | GUARD-D1 |
| `read_project_file` | `baseline.py` | GUARD-D1 |
| `compare_with_commit` | `baseline.py` | GUARD-D1 |
| `verify_committed_file` | `baseline.py` | GUARD-D1 |
| `parse_agreement_name` | `baseline.py` | GUARD-D5, GUARD-D6 |
| `read_agreement_name` | `baseline.py` | GUARD-D5, GUARD-D6 |
| `is_active_member` | `policy/loader.py` | GUARD-D1 |
| `load_agent_policy` | `policy/loader.py` | GUARD-D1 |
| `matches_glob_pattern` | `policy/paths.py` | GUARD-D2 |
| `evaluate_target_path` | `policy/paths.py` | GUARD-D2 |
| `check_guard` | `policy/evaluate.py` | GUARD-D2, GUARD-D3 |
| `Token` | `commands/tokens.py` | GUARD-D5 |
| `UNKNOWN` | `commands/tokens.py` | GUARD-D5 |
| `VARIABLE` | `commands/tokens.py` | GUARD-D5 |
| `DEFAULT_SEP` | `commands/tokens.py` | GUARD-D5 |
| `REQUIRED` | `commands/tokens.py` | GUARD-D5 |
| `MAX_TOKENS` | `commands/tokens.py` | GUARD-D5 |
| `MAX_TOKEN_CHARS` | `commands/tokens.py` | GUARD-D5 |
| `tokenize` | `commands/tokens.py` | GUARD-D5 |
| `tokenize_cmd` | `commands/cmd_parse.py` | GUARD-D5 |
| `is_cmd_switch` | `commands/cmd_parse.py` | GUARD-D5 |
| `strip_cmd_control` | `commands/cmd_parse.py` | GUARD-D5 |
| `PS_SINGLE_QUOTES` | `commands/token_helpers.py` | GUARD-D5 |
| `PS_DOUBLE_QUOTES` | `commands/token_helpers.py` | GUARD-D5 |
| `PS_DASHES` | `commands/token_helpers.py` | GUARD-D5 |
| `PS_WHITESPACE` | `commands/token_helpers.py` | GUARD-D5 |
| `norm_ps_dash` | `commands/token_helpers.py` | GUARD-D5 |
| `read_ps_escape` | `commands/token_helpers.py` | GUARD-D5 |
| `read_single_quoted` | `commands/token_helpers.py` | GUARD-D5 |
| `find_ps_herestring_end` | `commands/token_helpers.py` | GUARD-D5 |
| `read_ansi_c_quoted` | `commands/token_helpers.py` | GUARD-D5 |
| `scan_nested_in_body` | `commands/token_helpers.py` | GUARD-D5 |
| `read_heredoc_body` | `commands/token_helpers.py` | GUARD-D5 |
| `read_group` | `commands/token_helpers.py` | GUARD-D5 |
| `Statement` | `commands/statements.py` | GUARD-D5 |
| `unwrap_ps_group` | `commands/statements.py` | GUARD-D5 |
| `single_nested_parts` | `commands/statements.py` | GUARD-D5 |
| `iter_statements` | `commands/statements.py` | GUARD-D5 |
| `ProtectedContext` | `commands/context.py` | GUARD-D5 |
| `same_path` | `commands/context.py` | GUARD-D5 |
| `parts_ancestor` | `commands/context.py` | GUARD-D5 |
| `is_ancestor` | `commands/context.py` | GUARD-D5 |
| `strip_extended_prefix` | `commands/context.py` | GUARD-D5 |
| `plain_path_text` | `commands/context.py` | GUARD-D5 |
| `is_device_path` | `commands/context.py` | GUARD-D5 |
| `is_non_fs_provider` | `commands/context.py` | GUARD-D5 |
| `build_protected_context` | `commands/context.py` | GUARD-D5 |
| `normalize_shell_path` | `commands/context.py` | GUARD-D5 |
| `MAX_EXPANSIONS` | `commands/expand.py` | GUARD-D5 |
| `initial_env` | `commands/expand.py` | GUARD-D5 |
| `expand_vars` | `commands/expand.py` | GUARD-D5 |
| `expand_braces` | `commands/expand.py` | GUARD-D5 |
| `find_matching_paren` | `commands/expand.py` | GUARD-D5 |
| `is_ps_literal_list` | `commands/expand.py` | GUARD-D5 |
| `expand_stmt_tokens` | `commands/expand.py` | GUARD-D5 |
| `CD_COMMANDS` | `commands/collect.py` | GUARD-D5 |
| `POPD_COMMANDS` | `commands/resolve.py` | GUARD-D5 |
| `resolve_env` | `commands/resolve.py` | GUARD-D5 |
| `expand_cwds` | `commands/resolve.py` | GUARD-D5 |
| `BASH_ASSIGN_BUILTINS` | `commands/collect.py` | GUARD-D5 |
| `has_indirect_calls` | `commands/blocks.py` | GUARD-D5 |
| `has_repeatable` | `commands/blocks.py` | GUARD-D5 |
| `collect_env_and_cwds` | `commands/collect.py` | GUARD-D5 |
| `MAX_NESTED_ENTRIES` | `commands/nested.py` | GUARD-D8 |
| `PACKAGE_FOLDERS` | `commands/nested.py` | GUARD-D8 |
| `NestedSearchLimitError` | `commands/nested.py` | GUARD-D8 |
| `find_nested_project` | `commands/nested.py` | GUARD-D8 |
| `expand_wildcard` | `commands/nested.py` | GUARD-D8 |
| `scan_blocks` | `commands/blocks.py` | GUARD-D5 |
| `BlockScan` | `commands/blocks.py` | GUARD-D5 |
| `LoopBody` | `commands/blocks.py` | GUARD-D5 |
| `LoopValues` | `commands/blocks.py` | GUARD-D5 |
| `LoopValues.empty_at` | `commands/blocks.py` | GUARD-D5 |
| `LoopValues.env_for` | `commands/blocks.py` | GUARD-D5 |
| `LoopValues.without_values` | `commands/blocks.py` | GUARD-D5 |
| `split_script_values` | `commands/script_values.py` | GUARD-D5 |
| `names_that_may_be_empty` | `commands/empty_values.py` | GUARD-D5 |
| `without_empty` | `commands/empty_values.py` | GUARD-D5 |
| `empty_value_decision` | `commands/empty_values.py` | GUARD-D5 |
| `chain_from` | `commands/blocks.py` | GUARD-D5 |
| `in_background` | `commands/blocks.py` | GUARD-D5 |
| `rest_of_block` | `commands/blocks.py` | GUARD-D5 |
| `environment_value` | `commands/expand.py` | GUARD-D5 |
| `LoopValues.exported_for` | `commands/blocks.py` | GUARD-D5 |
| `LoopValues.end_exports` | `commands/blocks.py` | GUARD-D5 |
| `LoopValues.exports_all` | `commands/blocks.py` | GUARD-D5 |
| `WRAPPER_ARG_FLAGS` | `commands/wrappers.py` | GUARD-D5 |
| `ALL_NAMES` | `commands/child_env.py` | GUARD-D5 |
| `exported_names` | `commands/child_env.py` | GUARD-D5 |
| `child_env` | `commands/child_env.py` | GUARD-D5 |
| `EXPORTING_COMMANDS` | `commands/collect.py` | GUARD-D5 |
| `STDIN_FILES` | `commands/wrappers.py` | GUARD-D5 |
| `ENV_TEXT_RE` | `commands/wrappers.py` | GUARD-D5 |
| `TIMEOUT_ARG_FLAGS` | `commands/wrappers.py` | GUARD-D5 |
| `FIND_ACTIONS` | `commands/find_handler.py` | GUARD-D5 |
| `has_risky_command` | `commands/risk.py` | GUARD-D5 |
| `read_member` | `commands/token_helpers.py` | GUARD-D5 |
| `variable_names` | `commands/expand.py` | GUARD-D5 |
| `shell_path` | `commands/expand.py` | GUARD-D5 |
| `GLOB_CHARS` | `commands/targets.py` | GUARD-D5 |
| `MAX_WILDCARD_ENTRIES` | `commands/targets.py` | GUARD-D5 |
| `stop_decision` | `commands/decisions.py` | GUARD-D5 |
| `unclear_decision` | `commands/decisions.py` | GUARD-D5 |
| `unclear_folder_decision` | `commands/decisions.py` | GUARD-D5 |
| `match_seg` | `commands/targets.py` | GUARD-D5 |
| `cached_dir_entries` | `commands/targets.py` | GUARD-D5 |
| `evaluate_command_target` | `commands/targets.py` | GUARD-D5 |
| `ASSIGN_RE` | `commands/handlers.py` | GUARD-D5 |
| `COMPOUND_ASSIGN_RE` | `commands/handlers.py` | GUARD-D5 |
| `STACK_ROTATE_RE` | `commands/handlers.py` | GUARD-D5 |
| `MAX_TARGET_CHECKS` | `commands/handlers.py` | GUARD-D5 |
| `MAX_CWDS` | `commands/handlers.py` | GUARD-D5 |
| `BASH_DELETE` | `commands/handlers.py` | GUARD-D5 |
| `BASH_MOVE` | `commands/handlers.py` | GUARD-D5 |
| `CMD_DELETE` | `commands/handlers.py` | GUARD-D5 |
| `CMD_MOVE` | `commands/handlers.py` | GUARD-D5 |
| `SHELLS` | `commands/handlers.py` | GUARD-D5 |
| `CommandState` | `commands/handlers.py` | GUARD-D5 |
| `clone_state` | `commands/handlers.py` | GUARD-D5 |
| `cmd_name` | `commands/handlers.py` | GUARD-D5 |
| `xargs_command_index` | `commands/handlers.py` | GUARD-D5 |
| `check_across_cwds` | `commands/handlers.py` | GUARD-D5 |
| `check_targets` | `commands/handlers.py` | GUARD-D5 |
| `check_move` | `commands/handlers.py` | GUARD-D5 |
| `extract_cd_target` | `commands/handlers.py` | GUARD-D5 |
| `apply_cd_target` | `commands/handlers.py` | GUARD-D5 |
| `check_bash_mv` | `commands/handlers.py` | GUARD-D5 |
| `extract_inline_script` | `commands/wrappers.py` | GUARD-D5 |
| `extract_subshell_script` | `commands/wrappers.py` | GUARD-D5 |
| `check_process_input` | `commands/wrappers.py` | GUARD-D5 |
| `unwrap_command` | `commands/wrappers.py` | GUARD-D5 |
| `text_refusal` | `commands/decisions.py` | GUARD-D5 |
| `mask_literal_text` | `commands/sk8r_text.py` | GUARD-D5 |
| `COMMAND_WORDS` | `commands/wrappers.py` | GUARD-D5 |
| `check_unknown_command` | `commands/wrappers.py` | GUARD-D5 |
| `filter_safe_text_args` | `commands/safe_text.py` | GUARD-D5 |
| `GH_COMMANDS` | `commands/safe_text.py` | GUARD-D5 |
| `check_find` | `commands/find_handler.py` | GUARD-D5 |
| `GIT_COMMANDS` | `commands/git_handler.py` | GUARD-D9 |
| `is_risky_git` | `commands/git_handler.py` | GUARD-D9 |
| `check_git` | `commands/git_handler.py` | GUARD-D9 |
| `parse_git_pathspec` | `commands/git_pathspec.py` | GUARD-D9 |
| `check_git_pattern_in_cwd` | `commands/git_pathspec.py` | GUARD-D9 |
| `matching_worktrees` | `commands/git_pathspec.py` | GUARD-D9 |
| `GitGlob` | `commands/git_glob.py` | GUARD-D9 |
| `moves_work_tree` | `commands/git_env.py` | GUARD-D9 |
| `git_env_value` | `commands/git_env.py` | GUARD-D9 |
| `nickname_texts` | `commands/git_env.py` | GUARD-D9 |
| `GLOBAL_ARG_FLAGS` | `commands/git_env.py` | GUARD-D9 |
| `env_moves_work_tree` | `commands/git_env.py` | GUARD-D9 |
| `GitGlob.matches` | `commands/git_glob.py` | GUARD-D9 |
| `clean_pattern` | `commands/git_glob.py` | GUARD-D9 |
| `PATTERN_CHARS` | `commands/git_glob.py` | GUARD-D9 |
| `extract_git_exec_scripts` | `commands/git_exec.py` | GUARD-D9 |
| `check_git_exec` | `commands/git_exec.py` | GUARD-D9 |
| `PS_DELETE` | `commands/ps_handlers.py` | GUARD-D5 |
| `PS_MOVE` | `commands/ps_handlers.py` | GUARD-D5 |
| `PS_RENAME` | `commands/ps_handlers.py` | GUARD-D5 |
| `PS_COMPARISONS` | `commands/ps_handlers.py` | GUARD-D5 |
| `check_ps_cmd` | `commands/ps_handlers.py` | GUARD-D5 |
| `eval_join_path` | `commands/ps_handlers.py` | GUARD-D5 |
| `eval_ps_group` | `commands/ps_handlers.py` | GUARD-D5 |
| `split_ps_assign` | `commands/ps_handlers.py` | GUARD-D5 |
| `MAX_COMMAND_CHARS` | `commands/evaluate.py` | GUARD-D5 |
| `check_command` | `commands/evaluate.py` | GUARD-D5 |
| `WATCH_STATE_FILE` | `watch.py` | GUARD-D6 |
| `snapshot_rule_files` | `watch.py` | GUARD-D6 |
| `record_rule_state` | `watch.py` | GUARD-D6 |
| `check_rule_changes` | `watch.py` | GUARD-D6 |
| `check_session_rules` | `watch.py` | GUARD-D6 |

## Conscious decisions

### GUARD-D1: Fail-closed verification against Git `HEAD` and index without running repo hooks

- **Where:** `baseline.py` (`verify_committed_file`), `policy/loader.py` (`load_agent_policy`), `models.py` (`AgentPolicy`).
- **Problem:** An agent could edit `sk8r.toml` or `AGENTS.md` on disk (or stage a change) to grant itself permissions, or point `agents.agreement` at a symlink outside the repository.
- **Chosen design:** Both `sk8r.toml` and `agents.agreement` (default `AGENTS.md`) must be regular files inside the project root with no symlinked components, committed in Git `HEAD`, with on-disk bytes (CRLF normalized to LF) and staged index bytes matching `HEAD`. Git commands run with `empty_hooks_dir()`, `BASE_GIT_OVERRIDES`, and `sanitized_git_env()`. `[agents]` must define `lead` or `leads` (never both or empty), and every lead must be an active `[teammates]` entry. `[Intent]` `[Tested: test_guard_detects_missing_uncommitted_tampered_and_symlinked_policy]`
- **Ruled out:** Reading `sk8r.toml` directly from disk without checking Git `HEAD`, or allowing uncommitted policy files to authorize writes.
- **Conscious choice:** Requiring a Git repository with at least one committed `sk8r.toml` and agreement file is deliberate so rules count only once committed; non-Git folders fail closed with `no_git_baseline`.

### GUARD-D2: Owner-managed policy files and `never_create` path protection

- **Where:** `policy/paths.py` (`matches_glob_pattern`, `evaluate_target_path`), `policy/evaluate.py` (`check_guard`).
- **Problem:** Even an authorized teammate must not silently edit `sk8r.toml`, the project's agreement file, secret-like files matching `never_create`, or paths escaping the project root. Naive `fnmatchcase` on full paths also lets `*` cross `/` boundaries.
- **Chosen design:** When `target_path` is provided, `evaluate_target_path()` validates it via `validate_relative_path()`, blocks `sk8r.toml` and `policy.agreement` (case-insensitively on Windows) with `code="protected_path"`, and matches `never_create` patterns segment by segment using `fnmatch.fnmatchcase` (case-folded on Windows, exact on POSIX, with `**` matching zero or more whole path segments) returning `code="forbidden_path"`. `[Intent]` `[Tested: test_guard_blocks_owner_managed_and_never_create_paths]` Accented letters are compared in one form (NFC), because macOS treats both spellings as the same file. `[Tested: test_every_truck_sees_both_spellings_of_an_accent]` On Windows, a path with a colon, or with a part that ends in a dot or a space, is refused as `forbidden_path`, because Windows can open the protected file under such a name (`.env::$DATA`). `[Tested: test_guard_cli_refuses_stream_aliases]`
- **Ruled out:** Relying only on prompt instructions to keep agents away from policy and secret files.
- **Examples:** `*.pem` covers a file at the project root. `**/*.pem` also covers files in subdirectories. Use forward slashes in policy patterns on every platform.

### GUARD-D3: Actionable refusals and private decision metadata

- **Where:** `models.py` (`GuardDecision`), `policy/evaluate.py` (`check_guard`), `cli/commands/guard.py` (`cmd_guard_check`).
- **Problem:** Opaque refusals leave an unlisted or blocked agent stuck without knowing who owns the project or how to route a read-only proposal.
- **Chosen design:** Every `GuardDecision` carries `allowed`, `code`, `reason`, `leads`, `next_step`, `agreement_path`, and `target_path`, and optionally `rule` ([below](#rule-metadata-for-hook-explanations)) and `repair`. For `invalid_policy`, `repair` names the setting to fix without its value, and `policy_step()` turns it into the owner's next step for the hooks and the CLI. The Python API retains private decision metadata. Both CLI formats use fixed denial text and recovery steps because the raw reason, paths and next step can contain lead names or patterns. See [CLI-D2](cli.md#cli-d2-position-independent-global-flags-and-sanitized-encoding-safe-textjson-output). Unlisted model prose points to the owner without naming teammates. Hook replies omit the roster and use the same refusal for inactive and unknown models. `[Intent]` `[Tested: test_guard_allows_listed_model_and_blocks_unlisted_naming_leads]` `[Tested: test_cli_guard_check_and_explicit_setup_mode]`
- **Ruled out:** Returning a bare boolean or generic permission error without routing information.

### GUARD-D4: One Git call for both files, never cached

- **Where:** `baseline.py` (`read_committed_files`), `policy/loader.py` (`load_agent_policy`).
- **Problem:** The guard runs before every write. Three Git calls for each of the two files took most of its own time, about 130 ms on Windows.
- **Chosen design:** One `git cat-file --batch` returns the committed and the staged bytes of `sk8r.toml` and the agreement file. The guard reads each file once, the agreement only after `sk8r.toml` has passed. It compares those bytes, and parses the same bytes. To ask for both files at once, it takes the agreement's name from `sk8r.toml` before the check, but trusts that name only after `sk8r.toml` has passed. The same call asks for `HEAD:` and `HEAD:./`; both name the same tree only at the top of the repository's working folder. Output that doesn't have the exact expected form counts as no baseline. `[Tested: test_one_git_call_checks_both_files]` `[Tested: test_line_endings_do_not_count_as_changes]` `[Tested: test_every_difference_from_the_commit_is_refused]` `[Tested: test_only_the_top_of_a_repository_with_a_commit_counts]` `[Tested: test_the_agreement_is_read_once_and_only_after_the_policy_passed]` `[Tested: test_unexpected_git_output_is_not_a_baseline]`
- **Ruled out:** Caching the answer, because the check is only worth something when it's fresh. Comparing hashes from `git rev-parse`, which is weaker than comparing bytes and needs another call when Git holds CRLF line endings.
- **Ownership:** Only when Git reports dubious ownership does the guard probe the host configuration outside the repository and retry once with its ordered `safe.directory` entries. Git decides whether the exception applies. Removing it takes effect on the next check. A repository cannot grant itself trust. Unreadable baselines still block edits. [Tested: test_only_host_can_trust_a_different_owner]
- **Limits & failure modes:** An agreement file with a line break in its name has no baseline, because the names go to Git one per line.

### GUARD-D5: Client-independent delete/move command guard without Git subprocesses

PowerShell 5.1 scripts often use `if ($?) { ... }` after a command. The lexer marks a parenthesized
`$?` or `!$?` separately from other unknown values. Only a complete `if` or `elseif` condition before
a brace gets the Boolean treatment. The guard never guesses the previous command's outcome. It checks
every branch, including `else`, and still checks nested commands. Calls through `&` follow the same
rules inside and outside a branch. A known delete command still has its targets checked.
`[Tested: test_powershell_status_is_only_a_boolean_in_a_condition]`

`commands/sk8r_text.py` recognizes one direct, literal `sk8r` command in a known project folder.
It replaces only the following text values in the copy passed to the shell parser. The actual command stays unchanged.

| Command | Text |
| --- | --- |
| `commit` | `-m`, `--message` |
| `handoff write` | `--summary`, `--next`, `--notes` |
| `pulse set` | `--in-progress`, `--next` |
| `log append` | The message |

Paths, identities and other options still go through the ordinary check. The exception requires the first executable
on PATH to agree with the project-excluding program lookup. Explicit paths, local shadows, wrappers, extension
commands, variables, substitutions, redirects and command chains get the original check. The grammar deliberately
covers simple ASCII words and quoted prose only. Shell aliases and functions are invisible to PATH lookup.
For ambiguous text the hook names only a recognized command word from the built-in list.

- **Where:** `commands/` (`tokens.py`, `token_helpers.py`, `statements.py`, `context.py`, `expand.py`, `collect.py`, `resolve.py`, `targets.py`, `handlers.py`, `wrappers.py`, `find_handler.py`, `ps_handlers.py`, `evaluate.py`).
- **Problem:** File-edit checks do not stop `rm`, `mv`, `Remove-Item`, `Move-Item`, `Rename-Item`, or `find -delete` from deleting or moving the project folder, its Git history, the home folder, owner-managed files, or another sk8r project. Trying to simulate shell control flow (branches, loops, functions, `set -e`, `|| exit 1`, `pushd`/`popd`) leads to subtle bypasses whenever a shell behaves differently from the simulator.
- **Chosen design:** `check_command()` follows one rule: **when the guard isn't sure, it says no.** Instead of tracking control flow, `collect_env_and_cwds()` walks the tokenized statements (`statements.py`) and collects every working folder and every variable value a command could reach — across branches, loops, functions, blocks, `case`, `eval`/`trap`/`iex`, and `$PWD` (including a PowerShell variable set once from `Join-Path $PWD ...` and safe Bash `mktemp` assignments). Every delete, move, or rename is checked against all collected folders and values; repeatable constructs (`for`, `while`, `function`, `trap`, PowerShell script blocks) close `cd` targets to a fixed point up to `MAX_CWDS`. The one narrow exception is a direct `&&` chain (`cd build && rm -rf *`, `Set-Location build && Remove-Item *`), which narrows the folder for the next statement in that chain; any `;`, newline, `||`, `|`, subshell, or keyword prefix resets to the collected set. A command that defines a function or uses `eval`, `trap` or `iex` gets no exception at all, because those can change the folder in the middle of a chain. The exception also needs a `cd` that certainly runs: not after `||` or a pipe, not behind `!`, and with one possible value. A name or value that is only known when the command runs (`eval "$x"`, `declare -n`, `read "$x"`, `Set-Variable`, a second assignment in one PowerShell statement) makes all values unknown. A variable that is only set in a branch or after `&&` or `||` may also be empty, so `rm -rf "$D"/*` stops. `scan_blocks()` finds where a block ends, so a value set after `fi`, `done`, `esac` or `}` is certain again. When it loses count, everything after that point counts as inside a block. `[Tested: test_value_set_after_a_finished_block_is_certain]` A loop variable is certain inside its loop. After a loop that may be skipped, or that runs in its own process (`done | cat`), it may be empty (`LoopValues`). `[Tested: test_loop_value_is_certain_only_inside_a_loop_that_may_be_skipped]` `${d:?}` never counts as empty, because Bash stops there. `[Tested: test_a_required_value_is_never_empty]` The text given to a shell, as in `bash -c "rm -rf $d"`, is checked once for each possible value. `[Tested: test_every_value_inside_a_script_text_is_checked]` `[Tested: test_every_kind_of_variable_in_a_script_text_is_checked]` For Bash on Windows, folders are filled in with `/`, because `\` disappears when a shell reads the text again. `[Tested: test_current_and_home_folder_inside_a_script_text]` The guard also reads `trap`, options and `--` after `bash -c`, and refuses what a shell reads through `bash <(...)`. `[Tested: test_other_ways_to_hand_a_script_to_a_shell]` An inner shell only knows exported variables (`set -a` exports what is set after it, until `set +a`), so `d=build; bash -c 'rm -rf "$d"/*'` stops: there, `$d` is probably empty (`child_env()`). `[Tested: test_an_inner_shell_only_knows_exported_values]` In PowerShell, `$PWD.Path` is the folder, and any other member of a variable is unknown. `[Tested: test_powershell_members_are_not_part_of_the_path]` `[Tested: test_less_common_spellings_do_not_hide_a_command]` A value counts from the place where it's set: in an `&&` chain until that chain ends, and in a block until that block ends. In a list that ends in `&`, it only counts inside that list. When only a possibly empty value makes a command dangerous, the refusal says so and suggests `${name:?}`. `[Tested: test_a_value_that_may_be_empty_is_named]` A matrix of targets, ways to name them and ways to run the command checks that no combination gets through. `[Tested: test_every_way_to_name_and_run_a_protected_target_is_stopped]` `[Tested: test_the_same_commands_go_ahead_for_a_build_folder]` Setting `CDPATH` makes every folder unknown, and setting `IFS` makes every assigned value unknown. `[Tested: test_folder_or_value_that_can_still_change_is_not_certain]` When a target is safe in one possible folder and unsafe in another (or when the folder is unknown), `unclear_folder_decision()` stops with rewrite guidance: `Use \`cd build && rm -rf *\`, or name the folder: \`rm -rf build/*\`.` for Bash, and `Name the folder: \`Remove-Item build/*\`. In PowerShell 7, \`Set-Location build && Remove-Item *\` works too.` for PowerShell, because Windows PowerShell 5.1 has no `&&`. One shared wrapper reader (`wrappers.py`) unwraps `sudo`, `timeout`, `start`, `env`/`env -S`, `command`, `nohup`, `time`, `exec`, `builtin`, `nice`, `ionice`, `stdbuf`, `xargs`, and `find -exec`, marks chdir options (`-C`, `--chdir`, `-D`, `-WorkingDirectory`, `start /d`) as an uncertain folder, and stops unknown non-text commands whose arguments contain delete or move commands (as well as `rg --pre` / `--pre=` preprocessors). `[Tested: test_start_wrapper_unwraps_inner_command]` `[Tested: test_rg_pre_is_stopped_while_plain_searches_stay_allowed]` It protects the project root and ancestors, the home folder and its parents (including wildcards like `~/*` and `~/../*`), `.git` and linked worktree `gitdir`/`commondir` history (allowing `.git/index.lock`), owner-managed files and their holding directories, and other sk8r projects outside the system temp folder (unless the active project itself lives in temp). Wildcards are matched segment by segment (including above and below `.git`) and count as matching hidden names; `find` allows only a short junk-name allowlist (`__pycache__`, `*.pyc`, `node_modules`, `dist`, `build`, `.next`, `.turbo`, `coverage`, `*.tsbuildinfo`, `*.log`, ...) before the action (or `-type d -empty -delete`) without `,` or `!`, and still stops if a matched folder holds a protected file or another sk8r project. Every limit (`MAX_COMMAND_CHARS`, `MAX_TOKENS`, `MAX_TOKEN_CHARS`, `MAX_EXPANSIONS`, `MAX_TARGET_CHECKS`, `MAX_CWDS`, `MAX_WILDCARD_ENTRIES`, `MAX_NESTED_ENTRIES`, and nested depth `>= 4`) fails closed without raising. Reads `.git` and `sk8r.toml` directly without invoking Git so checks stay fast. `[Tested: test_bash_command_table]` `[Tested: test_powershell_command_table]` `[Tested: test_worktree_shared_git_dir_is_protected]` `[Tested: test_links_and_windows_paths]` `[Tested: test_custom_agreement_folder_and_temp_project_rule]` `[Tested: test_group_a_bash_bypasses_are_stopped]` `[Tested: test_group_a_powershell_bypasses_are_stopped]` `[Tested: test_group_b_everyday_commands_are_allowed]` `[Tested: test_group_c_limits_and_odd_inputs]` `[Tested: test_git_objects_wildcard_reports_project_git_history]` `[Tested: test_round2_bash_rules_stop_variants]` `[Tested: test_round2_powershell_rules_stop_variants]` `[Tested: test_round2_everyday_commands_are_allowed]` `[Tested: test_limits_say_unclear_and_brace_limit_is_fast]` `[Tested: test_home_folder_rules]` `[Tested: test_generated_combinations_never_let_protected_target_through]` `[Tested: test_rule1_and_rule2_folder_collection_and_and_chain_exception]` `[Tested: test_rule3_all_variable_values_count_anywhere]` `[Tested: test_rule5_chdir_options_and_unknown_commands_with_delete_args]` `[Tested: test_find_extra_safe_names_stop_if_protected_or_holding_sk8r_project]` `[Tested: test_wildcard_limit_is_10000_and_fast_on_thousands_of_entries]` `[Tested: test_generated_combinations_bash_and_powershell]` `[Tested: test_pwd_variables_and_powershell_join_path_assignment]` `[Tested: test_uncertain_folder_guidance_for_bash_and_powershell]` `[Tested: test_every_guard_limit_fails_closed]` `[Tested: test_thousands_of_entries_folder_fast_and_bounded]`
- **Other names for a drive (Windows):** `\\?\Volume{...}`, `\\?\GLOBALROOT\...` and `\\.\...` can lead to the same files under another name, so they are never clear, and the command is stopped. Only `\\?\C:\...` and `\\?\UNC\...` are read as normal paths. Up to 0.5.0, a `\\?\` was cut off and the rest was taken for a relative path. PowerShell's `FileSystem::` in front of a path is taken off in the same step, before anything else looks at it. `[Tested: test_another_name_for_the_drive_is_never_clear]`
- **PowerShell lexer traits:** PowerShell tokenization follows PowerShell's `CharTraits.cs` (`System.Management.Automation/engine/parser/CharTraits.cs`): all 24 `IsWhitespace` characters (including `U+0000`, `U+000B`, `U+000C`, `U+0085`, `U+00A0`, `U+1680`, `U+2000`–`U+200A`, `U+2028`, `U+2029`, `U+202F`, `U+205F`, `U+3000`), standalone `\r` newlines, mixed `IsSingleQuote` (`'` and `U+2018`–`U+201B`) and `IsDoubleQuote` (`"` and `U+201C`–`U+201E`) strings and here-strings, `IsDash` (`-` and `U+2013`–`U+2015`) on parameters and operators, `<#...#>` block comments as token separators (also inside groups), and `` `u{...} `` Unicode escapes. Common search tools (`rg`, `grep`, `egrep`, `fgrep`, `ag`, `ack`) are allowed to search for delete/move text in PowerShell just as in Bash, except `rg --pre` / `--pre=` before `--`. `printf` is also a text command in PowerShell (`wrappers.py`), the `gh` subcommands that talk to GitHub and never run a text from their arguments (such as `gh pr` and `gh issue`) are text in every shell while `gh alias`, add-ons and the rest are checked, `pytest -k`/`-m` filter values are exempt, and strictly read-only `sed` (no `e`, `w`, `-i`, `-f`) and `awk` (no `system`, pipes, redirects, `@`, `-f`, or function calls) expressions pass while execution forms stay stopped (`safe_text.py`). `[Tested: test_powershell_char_traits_whitespace_quotes_dashes_and_escapes]` `[Tested: test_safe_sed_awk_pytest_gh_and_printf_pass_while_exec_forms_stay_stopped]`
- **`cmd.exe` parsing:** `cmd_parse.py` (`tokenize_cmd`, `strip_cmd_control`) and `statements.py` handle both `cmd /c ...` subshells and direct `shell="cmd"` calls: unquoted `^` caret escapes (escaping `& | < > ( ) ^ "`, plus whitespace/`,;=` inside redirect targets so filenames like `2>a^ b` stay one token, and stripping `^\n` continuations while keeping ordinary spaces, delimiters, and switches as separators, matching real `cmd.exe`), Unicode whitespace separators (`ch.isspace()`), attached switches on built-ins and their operands (`del/q`, `rd/s/q`, `del/q"..."`, `del sk8r.toml/q`, `rd .git/s/q`), built-in punctuation separators (`del.`, `del+`, `del:`, `del[`), leading `@` echo-suppression prefixes, leading `,;=` delimiters, leading redirects reordered behind statement words, `( ... )` groups and `&` statement separators, `,` `;` `=` argument delimiters on `cmd` built-ins (including after `do`, `else`, and redirects, tracked in O(1)), `call`/`if`/`for ... do` wrappers, and `%VAR%` / `!VAR!` / `%i` variable expansion (`%CD%` -> `pwd`, `%USERPROFILE%`/`%HOME%` -> `home`, `%TEMP%`/`%TMP%` -> `env:temp`/`env:tmp`, other variables and `%__sk8r_unknown__%` from outer shells -> unknown). `[Tested: test_cmd_caret_switches_variables_separators_and_prefixes]` `[Tested: test_cmd_attached_operand_switches_and_unicode_spaces]`
- **Bash quoting, redirects & ANSI-C escapes:** Matches GNU Bash's `$"..."` locale double-quoted strings, exact `\u` (1–4 hex digits) vs `\U` (1–8 hex digits) widths and `\a`/`\b`/`\e`/`\f`/`\v`/`\cX` escapes in `$'...'` (`lib/sh/strtrans.c`), escaped single quotes inside `$'...'` when scanning `$(...)` subshells, and leading redirects reordered behind statement words (`>/dev/null cd .. && rm -rf ...`). GNU Bash `shellblank(c)` treats only space and tab as blanks. `[Tested: test_bash_locale_quotes_ansi_c_unicode_width_and_subshell_escapes]` `[Tested: test_bash_leading_redirect_preserves_cd_and_command]`
- **Ruled out:** Simulating shell control flow, invoking Git or loading full policy on every command check, trying to parse arbitrary scripting languages, or loosening unknown-command checks globally instead of narrowly allowing provably read-only `sed`, `awk`, `pytest -k`/`-m`, `gh` text subcommands, and PowerShell `printf` text arguments (`safe_text.py` and `wrappers.py`, keeping `sed` `e`/`w`/`-i`/`-f` and `awk` `system`/pipes/redirects/`@`/`-f`/calls stopped).
- **Conscious choices & boundaries:** Deliberately conservative — when the guard isn't sure, it says no (a question costs less than a lost project). Safe patterns that rely on control flow or pipelines stop and ask to be rewritten, including `cd build; rm -rf *`, `cd build || exit 1; rm -rf *`, `set -e; cd build; rm -rf *`, `pushd build; ...` without `&&`, `Set-Location build; Remove-Item *`, `Get-ChildItem ... | Remove-Item`, and unknown commands with delete/move text in their arguments (such as `python -c "print('rm -rf .git')"`). The guard reads a command the way the shell does, so special spaces, quotes and escapes that slip in by accident are covered. By choice, it does not chase names put together from pieces on purpose (such as `& ('r'+'m')`) and does not look inside scripts, `source`d files, interpreter calls without shell delete/move names (for example Python `shutil.rmtree`), or custom binaries: it is a helmet, not a wall or an antivirus.

#### Reading a command passed to xargs

An optional value can hide the command if Guard consumes the next word by mistake.
`xargs_command_index` follows the [GNU xargs option syntax](https://man7.org/linux/man-pages/man1/xargs.1.html).
The short options `-e`, `-i` and `-l` take optional values in the same word.
Their long forms `--eof`, `--replace` and `--max-lines` require an equals sign for a value.
Only options with required values can consume a separate word. Guard handles grouped short
options and stops parsing options at `--`. It also recognizes the required values of
[`-J`, `-R` and `-S` on FreeBSD](https://github.com/freebsd/freebsd-src/blob/main/usr.bin/xargs/xargs.1).
Guard refuses unknown options, abbreviated long names and missing required values.

Guard cannot see the future input stream. It stops recognized destructive commands with
input-dependent targets and applies the usual argument checks to other programs, including
unfamiliar wrappers. Plain text commands can still print words such as `rm`.
Guard inspects the command line only. If the input stream supplies the program name,
Guard can allow the command without knowing which program will run. Name the program
explicitly and use the stream for data.

[Tested: test_xargs_keeps_the_command_after_optional_values]
[Tested: test_xargs_checks_nested_commands_without_treating_data_as_code]

### GUARD-D6: Private-state rule-file watch for post-command notices

- **Where:** `watch.py` (`snapshot_rule_files`, `record_rule_state`, `check_rule_changes`, `check_session_rules`).
- **Problem:** Commands that bypass or don't match the delete/move filter can still alter `sk8r.toml`, the agreement file, or client guard settings.
- **Chosen design:** Stores normalized SHA-256 digests of `sk8r.toml`, the agreement file, and truck-supplied managed files in `guard-watch.json` inside `resolve_state_dir()` using atomic temp-file replacement so concurrent checks never corrupt the state file. `record_rule_state()` seeds the file at session start, `check_rule_changes()` diffs against it (falling back to Git `HEAD` via `read_committed_files()` for committed files if the state file is missing, oversized, or damaged—including deeply nested JSON), and `check_session_rules()` reports uncommitted policy or agreement drift at session start even when `sk8r.toml` was deleted (reading the committed agreement name from `HEAD`). `[Tested: test_detects_changed_appeared_and_disappeared_files]` `[Tested: test_missing_or_damaged_state_falls_back_to_commit]` `[Tested: test_concurrent_checks_do_not_fail]` `[Tested: test_session_rules_reports_uncommitted_policy_or_agreement]` `[Tested: test_uncommitted_local_settings_not_flagged_without_saved_state]` `[Tested: test_deleted_policy_with_custom_agreement_reports_only_policy]` `[Tested: test_deeply_nested_state_file_falls_back_cleanly]` `[Tested: test_deleted_policy_with_custom_agreement_rule_changes_only_names_policy]` `[Tested: test_concurrent_rule_change_reports_once]`
- **Ruled out:** Writing watch state into a committed project file, or failing loudly when the watch check encounters an error.
- **Limits & failure modes:** Only detects changes to `sk8r.toml`, the agreement file, and supplied managed files, after the command has already run.

### GUARD-D7: Every tool protects the guard files of all tools

- **Where:** `src/sk8r/trucks/shared/protected_files.py` (`GUARD_FILES`, `is_guard_path`, `is_guard_file`, `is_same_file`), used by all four trucks.
- **Problem:** Each truck protected only its own files. In a project with several tools, Claude Code could edit `.codex/hooks.json` and switch off the guard for Codex.
- **Chosen design:** One list names the settings, hooks, plugins and sk8r skills of all four tools. It also covers `.codex/`, OpenCode's plugin folders and `opencode.json` at any depth. A hard link to a listed file counts as that file. The command guard uses the same rule for paths (`is_guard_path`). `[Tested: test_commands_protect_the_same_paths_as_edits]` The list applies whether or not the project uses that tool, because a new settings file can also change what a guard does. `[Tested: test_every_tool_protects_the_guard_files_of_all_tools]` `[Tested: test_every_tool_denies_hard_links_to_another_tools_guard_file]` `[Tested: test_other_files_beside_the_guard_files_stay_writable]` `[Tested: test_a_plain_file_named_like_a_tool_folder_blocks_nothing]`
- **Ruled out:** Importing the names from the four trucks, which loads all of them for every check and makes them import each other. A test compares the list with the trucks instead. `[Tested: test_shared_list_covers_every_file_the_tools_manage]`
- **Conscious choice & boundary:** By choice, an agent can't edit these files even when that is the task — the person owns the rules and guard setup. Settings outside the project aren't covered.

### GUARD-D8: A folder that holds another sk8r project is protected too

- **Where:** `commands/nested.py` (`find_nested_project`, `expand_wildcard`), called by `commands/targets.py`.
- **Problem:** The guard stopped `rm -rf ../work/app` when `app` is a sk8r project, but not `rm -rf ../work`, which deletes the same project.
- **Chosen design:** Before a delete or move, the guard searches the target folder for a `sk8r.toml`, the nearest levels first. It does the same for every folder a wildcard matches. A pattern with `**` counts everything below that point. The check of `find` with a clean-up name uses the same search and the same limit. `[Tested: test_find_cleans_projects_with_large_package_folders]` Linked folders on Windows are followed once, because some delete commands follow them too. After `MAX_NESTED_ENTRIES` entries for one command, the guard isn't sure, so it says no. `[Tested: test_folder_that_holds_another_project_is_stopped_at_any_depth]` `[Tested: test_other_folders_can_still_be_deleted]` `[Tested: test_folder_too_large_to_search_is_stopped]` `[Tested: test_linked_folders_do_not_loop]`
- **Ruled out:** Searching package folders (`PACKAGE_FOLDERS`, such as `node_modules` and `.venv`). They're large and deleted often, and people don't keep projects in them. `[Tested: test_package_folders_are_not_searched]`
- **Limits & failure modes:** A project inside a package folder isn't found. Folders the guard can't read are skipped. The system temp folder isn't searched, unless the project itself is there.

### GUARD-D9: Stop `git rm`, `git mv`, `git worktree remove`, `git submodule foreach`, and `git rebase -x` on protected targets without calling Git

- **Where:** `commands/git_handler.py` (`GIT_COMMANDS`, `is_risky_git`, `check_git`), `commands/git_pathspec.py` (`parse_git_pathspec`, `check_git_pattern_in_cwd`, `matching_worktrees`), `commands/git_exec.py` (`extract_git_exec_scripts`, `check_git_exec`), wired from `evaluate.py`, `risk.py`, `find_handler.py`, `wrappers.py`, and `script_values.py`.
- **Problem:** `git rm` (including `--cached`), `git mv`, and `git worktree remove` could delete or move `sk8r.toml`, the agreement, guard files, the project, its Git history, or another sk8r project without triggering `rm`/`mv` checks, and `git submodule foreach` and `git rebase -x`/`--exec` could execute arbitrary shell commands without being inspected.
- **Chosen design:** Handles `git` and `git.exe` across Bash, PowerShell, and `cmd` without spawning Git. Parses global options before the subcommand (`-C`, `-c`, `--git-dir`, `--work-tree`, `--literal-pathspecs`, `--glob-pathspecs`, `--icase-pathspecs`), inline `GIT_DIR`/`GIT_WORK_TREE`, combined flags, `--`, `--pathspec-from-file` (refused as unclear), and Git pathspec magic (`:(top)`, `:/`, `:!`, `:^`, `:(icase)`, `:(glob)`, `:(literal)`). Also reads the short forms of options that Git accepts (`--no-d`, `--pathspec-fr`, `--ex`). Matches Git's default cross-directory `*` wildcards, sets such as `[a-z]`, and `..` inside a pattern against protected files, guard files, and nested sk8r projects. `GitGlob` walks the name once per pattern, so a long row of `*` can't hang the check. Patterns over 1,000 characters are refused. A set with a class such as `[[:lower:]]` counts as any character. Resolves `git worktree remove` short names directly from `.git/worktrees/*/gitdir`. Ordinary files and real dry runs (`-n`/`--dry-run` before `--`, not cancelled by `--no-dry-run`) stay allowed. `git submodule foreach` and `git rebase -x`/`--exec` parse their nested commands with the Bash checker (like `bash -c`, respecting exported environment and nesting depth), using an uncertain folder for `submodule foreach` (since each submodule runs in its own folder) and the repository root for `rebase -x`. `[Tested: test_git_rm_stops_protected_and_unclear_targets_without_calling_git]` `[Tested: test_git_mv_and_worktree_remove_protect_files_and_projects]` `[Tested: test_git_submodule_foreach_and_rebase_exec_check_nested_commands]`
- **Why:** `git rm`, `git mv`, and `git worktree remove` touch the exact same protected boundary as `rm` and `mv` (rule files, guard files, the repository, its Git history, and other sk8r projects), and `git submodule foreach` and `git rebase -x` / `--exec` execute arbitrary shell commands just like `bash -c`, `xargs`, and `find -exec`. Checking them statically preserves zero Git-subprocess overhead and fails closed on unclear targets or pathspecs. Leaving `git reset --hard`, `git clean`, `git checkout -- .`, `git restore`, `git switch -f`, `git stash drop`, `git branch -D`, and `git push --force` to the person is a conscious choice: sk8r protects the rules and the project, while unsaved work and branch history are the person's to manage. Checking whether a tree is dirty on each command would also add Git subprocess cost, still miss ignored files deleted by `git clean -fdx`, and constrain future changes since guard constraints only get tighter.
- **Ruled out:**
  - Invoking `git` during a check (adds per-command latency and complexity, and still misses ignored files under `git clean -fdx`).
  - Blocking `git reset --hard`, `git clean`, `git checkout -- .`, `git restore`, `git switch -f`, `git stash drop`, `git branch -D`, or `git push --force` (left to the person as a conscious choice, not a hidden limit).
  - Reading saved Git settings or looking up nicknames: it takes a Git call before each check. The guard reads the command, so settings in it that could move the target folder (`-c core.worktree`, `-c include.path`, `GIT_CONFIG_KEY_<n>`, `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM`) make a checked Git command unclear, and saved ones are the person's. Saving a nickname with a delete or move command in it (`git config alias.<name>`, `git -c alias.<name>=`) is stopped.
  - Allowing `--pathspec-from-file` without reading external files or guessing unknown targets (when the guard isn't sure, it says no).

## Rule metadata for hook explanations

The optional `GuardDecision.rule` distinguishes a matched `never_create` pattern from a path validation
failure. Both keep the CLI code `forbidden_path`. Command decisions distinguish protected resource kinds
(`owner_managed`, `guard_file`, `git_history`, `project_folder`, `home_folder`, `other_project`), uncertain
working folders (`unclear_folder_bash`, `unclear_folder`), and possibly empty shell
variables (`possibly_empty_variable_bash`, `possibly_empty_variable_powershell`) without copying shell input
into a hook reason. Guard files matched by `is_guard_path` classify as `guard_file` ahead of `owner_managed`.
The trucks map those rules to [stable refusal identifiers](trucks/shared.md#truck-d14-explain-a-refusal-inside-the-clients-reason-field).
The rule adds context only. The same first refusal still decides the action.
