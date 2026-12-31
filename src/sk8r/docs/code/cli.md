# CLI Entry Point (`sk8r.cli`)

## Summary

`sk8r.cli` provides a thin, zero-dependency stdlib CLI over `sk8r.core.project.Project` and `sk8r.docs`, exposed via `[project.scripts] sk8r = "sk8r.cli:main"` and `python -m sk8r`.

It keeps `sk8r.core` completely untouched and independent of terminal frameworks or AI clients: mutating workflows enforce fail-closed confirmation, locking, drift detection, local-mode isolation, and optional extension `before_action` gates via `Project` and the CLI safety guards, emit sanitized terminal text or pure-ASCII JSON, and return deterministic exit codes.

**Layout:** Package (`cli/`) divided cleanly into core plumbing (`models.py`, `parser.py`, `format.py`, `app.py`), command handlers under `commands/` (`inspect.py`, `context.py`, `setup.py`, `guard.py`, `records.py`, `undo.py`, `commit.py`), and the isolated extension trust boundary under `extensions/` (`guard.py`, `sanitize.py`, `loader.py`, `commands.py`), plus `src/sk8r/__main__.py`.

## Minimal runnable example

Run with `sk8r` installed (or `src` on `PYTHONPATH`) (uses a temporary folder only):

```python
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.cli import EXIT_OK, main

with TemporaryDirectory() as folder:
    root = Path(folder) / "day-trip"
    root.mkdir()
    state = Path(folder) / "state"
    common = ["--project", str(root), "--state-dir", str(state), "--json"]

    buf = io.StringIO()
    with redirect_stdout(buf):
        code = main([*common, "setup", "apply", "--mode", "project", "--yes"])
    assert code == EXIT_OK
    assert json.loads(buf.getvalue())["applied_count"] == 3

    buf = io.StringIO()
    with redirect_stdout(buf):
        code = main([*common, "pulse", "set", "--next", "Check train times"])
    assert code == EXIT_OK
    assert json.loads(buf.getvalue())["next_step"] == "Check train times"
```

## Reading order & file guide

Read the implementation files (plus `src/sk8r/__main__.py`) in this order:

1. `models.py` — Exit-code constants (`EXIT_OK`, `EXIT_ERROR`, `EXIT_USAGE`) and `CliUsageError`. Pure constants/exception with zero I/O (`CLI-D1`, `CLI-D4`).
2. `parser.py` — Pure stdlib `argparse` tree (`build_parser()`). Registers position-independent global flags (`--project`, `--state-dir`, `--local`, `--json`, repeatable `--ext`), merges `--ext` across parser levels, handles `ext run` intermixed flags and literal `--` pass-through consistently across Python 3.11–3.14 via `_ExtSubParser`, and disables flag prefix abbreviation (`allow_abbrev=False`) across every parser (`CLI-D1`, `CLI-D2`, `CLI-D3`, `CLI-D6`, `Q1`, `Q5`).
3. `format.py` — Pure output helpers (`emit_output()`, `emit_error()`, `sanitize_lines()`), `undo_plan_digest()`, and core-model-to-dict serializers (`*_to_dict()`). Sanitizes every human-readable text line by default (`sanitize=True`), falls back cleanly on non-UTF-8 streams, and emits strict pure-ASCII JSON (`ensure_ascii=True, allow_nan=False`) (`CLI-D2`, `CLI-D3`, `CLI-D4`).
4. `commands/inspect.py` *(strictly read-only boundary)* — `cmd_doctor()`, `cmd_status()`, `cmd_docs_list()`, and `cmd_docs_read()`. Never mutates disk; `docs` commands bypass `Project` construction completely (`CLI-D1`, `Q2`).
   - **Verify:** `test_cli_global_flags_and_json_output`, `test_cli_text_output_sanitization_and_local_mode_isolation`.
5. `commands/setup.py` *(high-stakes safety boundary)* — `follows_local_setup()`, `resolve_setup_mode()`, `cmd_setup_plan()`, `cmd_setup_check()`, and `cmd_setup_apply()`.
   - **Invariants:** Rejects `--local` combined with `--mode project`; requires an explicit `--mode project` or `--mode local`/`--local` choice on fresh projects where `sk8r.toml` does not yet exist; checks `--expect-digest` against `plan.plan_digest` (`SetupDriftError`); enforces `before_action` hooks before mutating; never bypasses `SetupEngine.apply_setup()` confirmation (`--yes` / `--dry-run`) or `--allow-external` gates (`CLI-D3`, `CLI-D6`, `Q3`).
   - **Verify:** `test_cli_setup_confirmation_and_failure_exit_codes`, `test_cli_text_output_sanitization_and_local_mode_isolation`, `test_cli_guard_check_and_explicit_setup_mode`.
6. `commands/records.py` — `cmd_pulse_read()`, `cmd_pulse_set()`, `cmd_log_read()`, and `cmd_log_append()`. Rejects empty `pulse set` calls and `log read --limit < 1` with `CliUsageError` before touching disk and enforces `before_action` hooks on writes (`CLI-D3`, `CLI-D4`, `CLI-D6`, `Q4`).
7. `commands/undo.py` *(high-stakes safety boundary)* — `cmd_undo_list()`, `cmd_undo_preview()`, `cmd_undo_restore()`, and `cmd_undo_resolve()`.
   - **Invariants:** Refuses `undo restore` in `--local` mode (`UnsafePathError`, `core.09d`) so project files stay untouched; checks `--expect-digest` against `undo_plan_digest(plan)` (`UndoError`, `core.20k`), binding both `history_digest` and the reviewed actionable item decisions; enforces `before_action` hooks before mutating; delegates confirmation (`--yes` / `--dry-run`), backup verification, and human-edit protection directly to `UndoStore.apply_undo()` (`CLI-D3`, `CLI-D6`).
   - **Verify:** `test_cli_undo_confirmation_and_plan_digest_pinning`, `test_cli_text_output_sanitization_and_local_mode_isolation`.
8. `commands/commit.py` *(high-stakes safety boundary)* — `commit_to_dict()` and `cmd_commit()`.
   - **Invariants:** Refuses `commit` in `--local` mode (`UnsafePathError`, `core.09d`), when `--project` is not the Git worktree root (`UnsafePathError`, `core.09d`), or during an in-progress merge/rebase/cherry-pick/revert (`GitOperationForbiddenError`, `core.10f`); validates message, single-line control-free author/committer identity, and explicit non-directory relative paths before touching Git; resolves unborn branch names from `HEAD`; requires `--yes` unless `--dry-run` (`ConfirmationRequiredError`, `core.08b`); enforces fail-closed `before_action` hooks with immutable payloads; delegates commit execution strictly to `CoreGit.commit()` (never pushes, merges, amends, or rewrites history) (`CLI-D5`).
   - **Verify:** `test_cli_commit_guards_merge_nested_and_path_scoped`, `test_cli_ext_opt_in_impersonation_and_lifecycle`.
9. `extensions/guard.py` *(high-stakes trust boundary)* — `trusted_search_paths()`, `scoped_trusted_sys_path()`, `safe_text()`, and `run_contained()`.
   - **Invariants:** Excludes `""`, `.`, CWD, and `project_root` (allowing nested active Python prefixes or enabled user site-packages inside those roots) from extension search paths, deduplicates paths, keeps `sys.path` scoped to trusted paths and captures stray callback stdout under `--json`, and normalizes callback/factory/registration exceptions (including `OSError`, `SystemExit`, overridden `__class__` properties, overridden `Sk8rError`/`ExtensionError` subclasses, and failing `__str__` methods) inside the guard with a final safe fallback into clean exact error types (`CLI-D6`, `Q6`).
   - **Verify:** `test_cli_ext_opt_in_impersonation_and_lifecycle`, `test_cli_ext_guards_isolation_and_serialization`, `test_cli_ext_callback_system_exit_containment`.
10. `extensions/sanitize.py` *(high-stakes trust boundary)* — `wrap_extension()`.
    - **Invariants:** Rebuilds every loaded `Extension` into exact built-in primitives and core dataclasses inside `run_contained()` (normalizing `name`, `version`, `api_version`, commands, checks, setup steps, moments, settings, messages, and guide topics) and wraps every callback to sanitize return values inside the guard (`before_action` decisions/dicts, doctor check dicts, setup step `PlannedAction` iterables/fields rejecting `None`/non-iterables, setting `safety_rank` integers, and setting `validator` strings) (`CLI-D6`, `Q6`).
    - **Verify:** `test_cli_ext_opt_in_impersonation_and_lifecycle`, `test_cli_ext_guards_isolation_and_serialization`, `test_cli_ext_callback_system_exit_containment`.
11. `extensions/loader.py` *(high-stakes trust boundary)* — `EXTENSION_ENTRY_POINT_GROUP`, `discover_extension_entry_points()`, `load_requested_extensions()`, `enforce_before_action()`, and `dispatch_after_action()`.
    - **Invariants:** Discovers entry points from `trusted_search_paths()` without importing any entry point unless explicitly named via `--ext <name>` (`CONN-D1`); requires `Extension.name == entry_point.name`; wraps factory loading and registration inside `run_contained()`; fails closed on missing/ambiguous entry points before loading any extension, and on load/register errors in strict mode while preserving `ext list` failure isolation (`CLI-D6`, `Q6`).
    - **Verify:** `test_cli_ext_opt_in_impersonation_and_lifecycle`, `test_cli_ext_guards_isolation_and_serialization`, `test_cli_ext_callback_system_exit_containment`.
12. `extensions/commands.py` — `ext_list_to_dict()`, `cmd_ext_list()`, and `cmd_ext_run()`.
    - **Invariants:** `ext list` inspects metadata without loading unrequested entry points and exits `1` on failures; `ext run` checks command existence (`core.15d`), enforces fail-closed `before_action` with immutable tuple `args`, runs handler execution, value coercion, JSON encoding, and error containment inside `run_contained()`, rejects cyclic values, duplicate stringified dict keys, and non-finite floats (`NaN`/`Infinity`) before JSON emission, skips text formatting in `--json` mode, and surfaces `after_action` failures (`CLI-D6`, `Q6`).
    - **Verify:** `test_cli_ext_opt_in_impersonation_and_lifecycle`, `test_cli_ext_guards_isolation_and_serialization`, `test_cli_ext_callback_system_exit_containment`.
13. `commands/guard.py` — `cmd_guard_check()` and `guard_decision_to_dict()`. Delegates to [`sk8r.guard`](guard.md) and renders its decision as sanitized text or JSON (`CLI-D2`, `CLI-D4`).
14. `app.py` — `build_project()`, `dispatch()`, and `main()`. Rejects missing or non-directory `--project` paths and `--ext` on offline `docs` with `CliUsageError` before constructing `Project`, loads only explicitly requested `--ext` names, converts `argparse` `SystemExit` to `int` exit codes, and translates `ConfirmationRequiredError`, `Sk8rError`, `CliUsageError`, and `OSError` deterministically without misclassifying `UnicodeError` as usage (`CLI-D1`, `CLI-D3`, `CLI-D4`, `CLI-D6`, `Q2`, `Q3`, `Q6`).

External callers import the public API (`CliUsageError`, `EXIT_ERROR`, `EXIT_OK`, `EXIT_USAGE`, `build_parser`, `main`) from `sk8r.cli` (`__init__.py`) or invoke `python -m sk8r` (`src/sk8r/__main__.py`).

## Commands

| Command | Action | Underlying core API |
| --- | --- | --- |
| `sk8r setup plan` | Preview setup actions without writing (`--guard` defaults to `strict`) | `Project.setup.plan_setup` |
| `sk8r setup check` | Exit `0` when up to date, `1` when actions or failures remain | `Project.setup.plan_setup` |
| `sk8r setup apply` | Apply setup actions (`--yes` unless `--dry-run` or empty; optional `--expect-digest`) | `Project.setup.apply_setup` |
| `sk8r context` | Show compact read-only project briefing (`--log-limit`, `--handoff-limit`, `--health-limit`, `--to`, `--no-health`) | `sk8r.context.build_project_context` |
| `sk8r doctor [--quick]` | Run read-only health checks; exit `1` if broken findings exist | `Project.doctor.run` |
| `sk8r guard check` | Verify committed `sk8r.toml` + agreement, optional `--model` and `--path`; exit `0` allow, `1` deny | `sk8r.guard.check_guard` |
| `sk8r status [--workspace [PATH]]` | Show Git worktree summary, or read-only multi-project workspace status from `.workspace/workspace.toml` | `Project.git()`, `sk8r.workspace.inspect_workspace_status` |
| `sk8r handoff write\|latest\|list\|read\|close` | Create, inspect, list summaries of, or close session handoffs | `sk8r.handoff.open_handoff_service` |
| `sk8r commit` | Make a safe local commit (`-m/--message`, repeatable `--path`, optional `--author-name`/`--author-email`, `--yes` unless `--dry-run`; blocked in `--local` mode) | `CoreGit.commit` |
| `sk8r ext list` | List installed `sk8r.extensions` entry points (metadata only), loaded `--ext` extensions, and any load/register failures | `Project.connection` |
| `sk8r ext run <cmd> [args...]` | Run a command registered by an explicitly loaded `--ext` extension | `CoreConnection.run_command` |
| `sk8r docs list` | List packaged offline doc topics | `sk8r.docs.list_topics` |
| `sk8r docs read <topic>` | Read a packaged offline doc topic | `sk8r.docs.read` |
| `sk8r mcp serve` | Run the read-only MCP stdio server pinned to `--project` (refuses `--ext`, follows saved local setup) | `sk8r.mcp.serve_stdio` |
| `sk8r pulse read\|set` | Read or update `TODO.md` Pulse (`--in-progress`/`--clear-in-progress`, `--next`/`--clear-next`) | `Project.records()` |
| `sk8r log read\|append` | Read tail (`--limit >= 1`) or append an entry to `log.md` | `Project.records()` |
| `sk8r undo list\|preview\|restore\|resolve` | Inspect undo history, preview, restore the latest change, or every change with `--all` (`--yes` unless `--dry-run` or empty; optional `--expect-digest`; blocked in `--local` mode), or resolve recovery markers (`--id <id> --yes`, `--all --yes --expect-digest <digest>`, or `--dry-run`) | `Project.undo` |

Global flags (`--project`, `--state-dir`, `--local`, `--json`, repeatable `--ext <name>`) are accepted before, between, or after subcommands (`--ext` is disallowed on offline `docs` commands).

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `EXIT_OK` | `models.py` | CLI-D4 |
| `EXIT_ERROR` | `models.py` | CLI-D4 |
| `EXIT_USAGE` | `models.py` | CLI-D4 |
| `CliUsageError` | `models.py` | CLI-D4 |
| `build_parser` | `parser.py` | CLI-D1, CLI-D2, CLI-D3, CLI-D6, Q1, Q5 |
| `_add_common_flags` | `parser.py` | CLI-D2, Q1, Q5 |
| `emit_output` | `format.py` | CLI-D2 |
| `emit_error` | `format.py` | CLI-D2, CLI-D4 |
| `sanitize_lines` | `format.py` | CLI-D2 |
| `action_to_dict` | `format.py` | CLI-D2 |
| `setup_plan_to_dict` | `format.py` | CLI-D2 |
| `setup_result_to_dict` | `format.py` | CLI-D2, CLI-D4 |
| `doctor_report_to_dict` | `format.py` | CLI-D2 |
| `status_to_dict` | `format.py` | CLI-D2 |
| `pulse_to_dict` | `format.py` | CLI-D2 |
| `log_entry_to_dict` | `format.py` | CLI-D2 |
| `undo_record_to_dict` | `format.py` | CLI-D2 |
| `damaged_record_to_dict` | `format.py` | CLI-D2 |
| `undo_plan_digest` | `format.py` | CLI-D2, CLI-D3 |
| `guard_decision_to_dict` | `commands/guard.py` | CLI-D2 |
| `cmd_guard_check` | `commands/guard.py` | CLI-D1, CLI-D4 |
| `undo_plan_to_dict` | `format.py` | CLI-D2, CLI-D3 |
| `undo_result_to_dict` | `format.py` | CLI-D2, CLI-D4 |
| `cmd_context` | `commands/context.py` | CLI-D1, CLI-D2, CLI-D4, CLI-D7 |
| `cmd_doctor` | `commands/inspect.py` | CLI-D1, CLI-D2, CLI-D4 |
| `cmd_status` | `commands/inspect.py` | CLI-D1, CLI-D2 |
| `workspace_status_to_dict` | `commands/inspect.py` | CLI-D2 |
| `format_workspace_status_lines` | `commands/inspect.py` | CLI-D2 |
| `cmd_workspace_status` | `commands/inspect.py` | CLI-D1, CLI-D2, Q2 |
| `handoff_summary_to_dict` | `commands/handoff.py` | CLI-D2 |
| `handoff_to_dict` | `commands/handoff.py` | CLI-D2 |
| `cmd_handoff_write` | `commands/handoff.py` | CLI-D2, CLI-D3, CLI-D6 |
| `cmd_handoff_latest` | `commands/handoff.py` | CLI-D1, CLI-D2 |
| `cmd_handoff_list` | `commands/handoff.py` | CLI-D2, CLI-D4 |
| `cmd_handoff_read` | `commands/handoff.py` | CLI-D1, CLI-D2 |
| `cmd_handoff_close` | `commands/handoff.py` | CLI-D2, CLI-D3, CLI-D6 |
| `cmd_docs_list` | `commands/inspect.py` | CLI-D1, CLI-D2, Q2 |
| `cmd_docs_read` | `commands/inspect.py` | CLI-D1, CLI-D2, CLI-D4, Q2 |
| `cmd_mcp_serve` | `commands/mcp.py` | CLI-D1, CLI-D6, CLI-D7 |
| `resolve_setup_mode` | `commands/setup.py` | CLI-D3, Q3 |
| `follows_local_setup` | `commands/setup.py` | CLI-D7, Q3 |
| `cmd_setup_plan` | `commands/setup.py` | CLI-D3 |
| `cmd_setup_check` | `commands/setup.py` | CLI-D3, CLI-D4 |
| `cmd_setup_apply` | `commands/setup.py` | CLI-D3, CLI-D4, Q3 |
| `cmd_pulse_read` | `commands/records.py` | CLI-D1, CLI-D2 |
| `cmd_pulse_set` | `commands/records.py` | CLI-D3, CLI-D4, Q4 |
| `cmd_log_read` | `commands/records.py` | CLI-D2, CLI-D4 |
| `cmd_log_append` | `commands/records.py` | CLI-D2, CLI-D3 |
| `cmd_undo_list` | `commands/undo.py` | CLI-D2, CLI-D3 |
| `cmd_undo_preview` | `commands/undo.py` | CLI-D2, CLI-D3 |
| `cmd_undo_restore` | `commands/undo.py` | CLI-D3, CLI-D4 |
| `cmd_undo_resolve` | `commands/undo.py` | CLI-D3, CLI-D4 |
| `commit_to_dict` | `commands/commit.py` | CLI-D2, CLI-D5 |
| `cmd_commit` | `commands/commit.py` | CLI-D3, CLI-D5 |
| `trusted_search_paths` | `extensions/guard.py` | CLI-D6 |
| `scoped_trusted_sys_path` | `extensions/guard.py` | CLI-D6 |
| `safe_text` | `extensions/guard.py` | CLI-D6 |
| `run_contained` | `extensions/guard.py` | CLI-D6 |
| `wrap_extension` | `extensions/sanitize.py` | CLI-D6 |
| `EXTENSION_ENTRY_POINT_GROUP` | `extensions/loader.py` | CLI-D6 |
| `discover_extension_entry_points` | `extensions/loader.py` | CLI-D6 |
| `load_requested_extensions` | `extensions/loader.py` | CLI-D6, Q6 |
| `enforce_before_action` | `extensions/loader.py` | CLI-D5, CLI-D6 |
| `dispatch_after_action` | `extensions/loader.py` | CLI-D5, CLI-D6 |
| `ext_list_to_dict` | `extensions/commands.py` | CLI-D2, CLI-D6 |
| `cmd_ext_list` | `extensions/commands.py` | CLI-D2, CLI-D4, CLI-D6, Q6 |
| `cmd_ext_run` | `extensions/commands.py` | CLI-D2, CLI-D4, CLI-D6 |
| `build_project` | `app.py` | CLI-D1, CLI-D3, CLI-D6, Q2, Q3, Q6 |
| `dispatch` | `app.py` | CLI-D1, CLI-D6, Q2 |
| `main` | `app.py` | CLI-D1, CLI-D4 |

## Conscious decisions

### CLI-D1: Thin domain-aligned stdlib package outside `sk8r.core`

- **Where:** `models.py`, `parser.py`, `format.py`, `commands/inspect.py`, `commands/setup.py`, `commands/records.py`, `commands/undo.py`, `app.py`, `__init__.py`, `src/sk8r/__main__.py`.
- **Problem:** Users and scripts need a runnable `sk8r` CLI over `sk8r.core` without introducing runtime dependencies, polluting `sk8r.core` with terminal I/O, or coupling the package to any AI client.
- **Chosen design:** Use stdlib `argparse` and `json` under `src/sk8r/cli/`. Group handlers by command domain in `commands/` so related reads and writes are easy to find together. Keep extension discovery and callback handling in `extensions/` so their trust boundary has a clear home. Reuse `Project` as the composition root via `build_project()` and dispatch `docs` directly to `sk8r.docs` without initializing a workspace. `[Intent]` `[Tested: test_cli_global_flags_and_json_output]`
- **Ruled out:** Third-party CLI frameworks (`click`/`typer`), placing CLI parsing inside `sk8r.core`, or splitting commands into `read_cmds`/`write_cmds` where read subcommands (`pulse read`, `log read`, `undo list`, `undo preview`) end up inside a write module.
- **Limits & failure modes:** No shell completion. Interactive chat workflows remain separate from this CLI; AI tools connect through [trucks](trucks/shared.md) with `--ext`.

### CLI-D2: Position-independent global flags and sanitized, encoding-safe text/JSON output

`no_git_baseline` can mean Git refused access or a commit is missing. The owner checks Doctor and both files.
`guard check` builds both output formats from one redacted result. Denials use
catalogue summaries and fixed recovery steps. For `invalid_policy`, the step names
the setting to fix without its value. Raw decision prose can contain
private names, patterns and file paths, even when the policy is invalid.
JSON retains the keys but always returns `leads: []` and `agreement_path: null`.
A denied `target_path` is null except for a display-safe root filename checked
against `never_create`. Earlier model or policy failures cannot verify the
target, so they suppress it. Allowed paths, decision codes and exit codes
retain their previous meaning. [Tested: test_guard_cli_keeps_private_details_out_of_text_and_json]


- **Where:** `parser.py` (`build_parser`, `_add_common_flags`), `format.py` (`emit_output`, `emit_error`, `sanitize_lines`, `*_to_dict`), `commands/inspect.py` (`cmd_docs_list`, `cmd_docs_read`).
- **Problem:** Users place flags like `--json`, `--project`, `--state-dir`, or `--local` before, between, or after subcommands; untrusted on-disk data (including `log.md` timestamps and `history.jsonl` record IDs) can contain ANSI escapes or bidi overrides; and non-UTF-8 terminals (such as Windows `cp1252` pipes) can raise `UnicodeEncodeError` after a write already succeeded.
- **Chosen design:**
  - Attach shared flags to root, group, and leaf subparsers using `argparse.SUPPRESS` on nested parsers (`Q1`).
  - Follow [handoff visibility](handoff.md#handoff-d5-a-handoff-never-grants-permission). Include `git_tracked` and `trust_notice` on each JSON record. Mark tracked paths in text output and warn that the sender name is unverified.
  - Sanitize every complete human-readable text line inside `emit_output()` by default (`sanitize=True`) and every error line in `emit_error()` via `sanitize_display_text()`, while passing `sanitize=False` only for trusted repo-packaged docs in `cmd_docs_list()` and `cmd_docs_read()`.
  - Serialize `--json` payloads with `ensure_ascii=True` so C0/C1 controls, bidi overrides, and non-ASCII characters are safely escaped as ASCII `\uXXXX` sequences, and write text streams through `_write_text()` with `errors="replace"` fallback on `UnicodeEncodeError`. `[Intent]` `[Tested: test_cli_global_flags_and_json_output]` `[Tested: test_cli_text_output_sanitization_and_local_mode_isolation]` `[Tested: test_cli_error_exit_codes]`
- **Ruled out:** Per-field manual sanitization (easy to miss persisted fields like `timestamp` or `record_id`), `ensure_ascii=False` (passes raw bidi/C1 bytes and breaks `cp1252` stdout), or requiring global flags strictly before the first subcommand.
- **Limits & failure modes:** `argparse` usage errors print plain text to stderr even when `--json` is passed.

### CLI-D3: Non-interactive fail-closed confirmation, digest pinning, and local-mode isolation

- **Where:** `parser.py` (`build_parser`), `format.py` (`undo_plan_digest`, `undo_plan_to_dict`), `commands/setup.py` (`resolve_setup_mode`, `cmd_setup_plan`, `cmd_setup_check`, `cmd_setup_apply`), `commands/undo.py` (`cmd_undo_preview`, `cmd_undo_restore`), `commands/records.py` (`cmd_pulse_set`, `cmd_log_append`), `app.py` (`build_project`).
- **Problem:** Scripted or agent-invoked CLI runs must never block on interactive `input()` prompts, must never let abbreviated flags (`--y`, `--a`) grant approval, must not silently create directories for a mistyped `--project` path, must prevent `--local` operations from mutating `project_root` (even via shared undo history), and should allow callers to pin an exact previewed action set across separate preview and apply invocations.
- **Chosen design:**
  - Require `--project` to point to an existing directory in `build_project()` (`CliUsageError`, exit `2`) before constructing `Project`, so mistyped paths fail closed without creating directories or state (`Q3`). `[Intent]` `[Tested: test_cli_error_exit_codes]`
  - Disable `argparse` prefix abbreviation (`allow_abbrev=False`) on the root parser and every subparser so `--y` and `--a` fail with exit `2` before any mutation. `[Intent]` `[Tested: test_cli_setup_confirmation_and_failure_exit_codes]`
  - Keep every mutating command non-interactive and fail-closed: `cmd_setup_apply()` forwards `confirmed=args.yes`, `dry_run=args.dry_run`, and `allow_external=args.allow_external` to `SetupEngine.apply_setup()`, and `cmd_undo_restore()` forwards `confirmed=args.yes` and `dry_run=args.dry_run` to `UndoStore.apply_undo()`. Both accept an optional `--expect-digest` matched against `plan.plan_digest` (`SetupDriftError`, `core.22a`) or `undo_plan_digest(plan)` (`UndoError`, `core.20k`), with `undo_plan_digest()` hashing `plan.history_digest`, every item's `(record_id, relative_path, kind, will_undo, reason)`, and damaged records so newly actionable or newly skipped files between preview and restore are rejected. `[Intent]` `[Tested: test_cli_setup_confirmation_and_failure_exit_codes]` `[Tested: test_cli_undo_confirmation_and_plan_digest_pinning]`
  - Propagate `local_mode` into `Project(...)` for both `--local` and `--mode local` (`Q3`), and fail closed in `cmd_undo_restore()` with `UnsafePathError` (`core.09d`) whenever `project.local_mode` is `True` so `--local undo restore` can never modify or delete project files from a shared state folder. `cmd_undo_resolve()` requires `--yes` with mutually exclusive `--id` or `--all` (or `--dry-run` to preview); `--all` also requires `--expect-digest` from the preview, `before_action` hooks run first (`undo.resolve`), and `--all` exits `1` while a corrupt marker remains. It operates only inside `state_dir/unfinished/`, so it remains safe even with `--local`. `[Intent]` `[Tested: test_cli_text_output_sanitization_and_local_mode_isolation]` `[Tested: test_undo_resolve_cli_unblocks_path_and_history_index_follows_the_file]` `[Tested: test_resolve_all_clears_only_the_previewed_markers]` `[Tested: test_extension_can_block_resolve]` `[Tested: test_resolve_all_is_incomplete_while_a_corrupt_marker_remains]`
- **Ruled out:** Interactive `y/N` prompts, allowing `argparse` flag abbreviation on approval flags, silently `mkdir`-ing mistyped `--project` paths, pinning undo only to `history_digest` (misses files whose working-tree state changed between preview and restore), or letting `--local undo restore` touch project files.
- **Evidence:** `test_cli_setup_confirmation_and_failure_exit_codes` and `test_cli_undo_confirmation_and_plan_digest_pinning` prove unconfirmed apply/restore and `--y`/`--a` abbreviations exit `2` without writing, `--expect-digest` mismatches (including a skipped `TODO.md` becoming newly actionable after preview) exit `1` without writing, `--dry-run` writes nothing, `--yes` applies safely while leaving human-edited files intact, and `setup apply` exits `1` (`"ok": false`) on non-empty `plan.failures`. `test_cli_text_output_sanitization_and_local_mode_isolation` proves `--local` and `--mode local` keep `project_root` empty and `--local undo restore --yes` fails closed without touching prior project files. `[Tested: test_cli_setup_confirmation_and_failure_exit_codes]` `[Tested: test_cli_undo_confirmation_and_plan_digest_pinning]` `[Tested: test_cli_text_output_sanitization_and_local_mode_isolation]`
- **Limits & failure modes:**
  - When `--expect-digest` is omitted, both `setup apply` and `undo restore` re-plan immediately before applying (locking still protects against concurrent writes during apply, but changes between an earlier preview and the apply invocation are not rejected unless `--expect-digest` is passed).
  - `--guard` defaults to `"strict"` on `setup plan`, `setup check`, and `setup apply`, matching `SetupEngine.plan_setup()`; running `setup check` or `setup apply` without `--guard` on an existing `"soft"` or `"off"` project proposes tightening it back to `"strict"`.

### CLI-D4: Deterministic exit codes and structured error reporting

- **Where:** `models.py` (`EXIT_OK`, `EXIT_ERROR`, `EXIT_USAGE`, `CliUsageError`), `app.py` (`main`), `format.py` (`emit_error`, `setup_result_to_dict`, `undo_result_to_dict`), `commands/inspect.py` (`cmd_doctor`, `cmd_docs_read`), `commands/setup.py` (`cmd_setup_check`, `cmd_setup_apply`), `commands/records.py` (`cmd_pulse_set`, `cmd_log_read`), `commands/undo.py` (`cmd_undo_restore`).
- **Problem:** Shell scripts, CI checks, and AI agents need predictable exit codes distinguishing healthy runs from domain/health failures and usage/confirmation rejections — without catching `UnicodeError` (a `ValueError` subclass) as a usage error after a write succeeds.
- **Chosen design:**
  - `EXIT_OK` (`0`): command succeeded (including healthy `doctor`, up-to-date `setup check`, and completed `undo restore` runs — even partial restores where human-edited files are intentionally left untouched; callers inspect `left_count` and `damaged` in JSON).
  - `EXIT_ERROR` (`1`): `doctor` found `broken` items, `setup check` found pending actions or failures, `setup apply` had non-empty `plan.failures`, or a domain/I/O error (`Sk8rError`, `OSError`) occurred.
  - `EXIT_USAGE` (`2`): invalid CLI usage (`argparse` errors converted from `SystemExit` to `int`, missing or non-directory `--project`, conflicting `--local` + `--mode project`, empty `pulse set`, `log read --limit < 1`, invalid doc topic `CliUsageError`) or `ConfirmationRequiredError`.
  - Catch `CliUsageError` rather than bare `ValueError` in `main()`, and write errors to `stderr` via `emit_error()` with `"message_id"` included in JSON whenever a `Sk8rError` carries one. `[Intent]` `[Tested: test_cli_error_exit_codes]` `[Tested: test_cli_setup_confirmation_and_failure_exit_codes]` `[Tested: test_cli_undo_confirmation_and_plan_digest_pinning]` `[Tested: test_cli_text_output_sanitization_and_local_mode_isolation]`
- **Ruled out:** Catching bare `ValueError` (swallows `UnicodeEncodeError`/`UnicodeDecodeError` as exit `2`), exiting `0` when `setup apply` has `plan.failures`, or printing errors to `stdout`.
- **Limits & failure modes:** Unhandled unexpected runtime exceptions propagate with Python's default traceback rather than being swallowed.

### CLI-D5: Safe, fail-closed local commits over `CoreGit`

- **Where:** `commands/commit.py` (`commit_to_dict`, `cmd_commit`), `parser.py` (`build_parser`), `app.py` (`dispatch`).
- **Problem:** Users and scripts need to make path-scoped or staged local Git commits from the CLI without exposing history-rewriting or network flags, without mutating project repositories in `--local` mode, without completing pending merges or committing outside `--project`, and without committing unintentionally when confirmation is omitted.
- **Chosen design:**
  - Block `sk8r commit` whenever `project.local_mode` is `True` or `project.project_root` does not match `repo.info.root` (`UnsafePathError`, `core.09d`), so `--path` and staged commits always stay scoped to the exact Git worktree root.
  - Refuse to commit while an in-progress Git operation (`MERGE_HEAD`, `CHERRY_PICK_HEAD`, `REVERT_HEAD`, `REBASE_HEAD`, `rebase-merge`, `rebase-apply`) exists in `repo.info.git_dir` (`GitOperationForbiddenError`, `core.10f`).
  - Validate non-empty, NUL-free `-m/--message`, single-line control-free `--author-name`/`--author-email` (which set Git `user.name`/`user.email` for both author and committer; `CliUsageError`, exit `2`), and relative `--path` entries (`validate_relative_path()`, deduplicated preserving order; existing/deleted directories are rejected with `CliUsageError` and ignored/unstageable untracked paths are rejected with `GitError` before touching the Git index) before touching Git, and resolve unborn branch names from `HEAD`.
  - Support `--dry-run` (taking precedence over `--yes`) to preview branch, message, and paths/staged files (noting when nothing is staged) without modifying Git, and fail closed with `ConfirmationRequiredError` (`core.08b`, exit `2`) whenever neither `--dry-run` nor `--yes` is passed.
  - Enforce fail-closed `before_action` hooks with immutable tuple payloads (`paths`, `staged`) and `repo_root`/`message` before invoking `CoreGit.commit()`, refresh branch and `repo.status()` after committing so JSON `branch` and `staged` reflect post-commit state, and surface any `after_action` hook failures. Never expose `--amend`, `--force`, `--all`, push, or merge flags. `[Intent]` `[Tested: test_cli_commit_guards_merge_nested_and_path_scoped]` `[Tested: test_cli_ext_opt_in_impersonation_and_lifecycle]`
- **Ruled out:** Adding a general Git passthrough, committing without `--yes`, committing from a nested subdirectory with ambiguous root scope, accepting directory `--path` arguments, completing pending merges, or allowing `sk8r commit` in `--local` mode.
- **Limits & failure modes:** `--dry-run` validates repo discovery, root match, merge state, message, identity, non-directory paths, and ignored/unstageable untracked paths without simulating Git's full index/tree commitability checks; pass explicit file paths to `--path` and pass `--message=-text` when a commit message starts with `-`.

### CLI-D6: Explicit opt-in extension loading via `sk8r.extensions` entry points

- **Where:** `extensions/guard.py` (`trusted_search_paths`, `scoped_trusted_sys_path`, `safe_text`, `run_contained`), `extensions/sanitize.py` (`wrap_extension`), `extensions/loader.py` (`EXTENSION_ENTRY_POINT_GROUP`, `discover_extension_entry_points`, `load_requested_extensions`, `enforce_before_action`, `dispatch_after_action`), `extensions/commands.py` (`ext_list_to_dict`, `cmd_ext_list`, `cmd_ext_run`), `parser.py` (`build_parser`, `_add_common_flags`), `app.py` (`build_project`, `dispatch`).
- **Problem:** External packages and client trucks need a zero-dependency way to plug into `sk8r` CLI commands (`doctor`, `setup`, `pulse`, `log`, `undo`, `commit`, `ext list|run`) without violating `CONN-D1`, without letting an untrusted repository's `sk8r.toml` execute Python imports, and without letting repo-local `.dist-info`/`.py` files hijack `--ext` under `python -m sk8r`.
- **Chosen design:**
  - Discover installed extension metadata from stdlib `importlib.metadata.distributions(path=trusted_paths)` filtering out `""`, `.`, CWD, and `project_root` (trusting nested active Python prefixes or enabled user site-packages), deduplicating search paths, normalizing non-string iterable callback containers, and scoping `sys.path` to `trusted_paths` across `entry_point.load()`, factory invocation, every wrapped extension callback (commands, hooks, doctor checks, setup steps, and setting validators), and `ext run` result serialization. Never call `.load()` on any entry point unless explicitly named via `--ext <name>`.
  - Validate requested names (`CliUsageError` on blank or Unicode control/line-separator characters), reject `--ext` on offline `docs` commands (`CliUsageError`), deduplicate repeated `--ext` names, fail closed with `ExtensionError` on missing or ambiguous entry points before loading any extension, require `Extension.name == entry_point.name`, catch `SystemExit` at load and every callback boundary, and capture stray callback stdout under `--json` so neither stdout nor error stderr JSON is corrupted.
  - In `build_project()`, load requested extensions via `Project.connection.load_factory()` in strict mode for every command except `ext list` (`Q6`), so broken requested extensions abort mutating or check commands before anything runs, while `ext list` reports `available`, `loaded`, and `failures` and exits `1` when failures exist.
  - Enforce fail-closed `before_action` hooks (with immutable tuple payloads) across all mutating CLI commands (`setup apply`, `undo restore`, `undo resolve`, `pulse set`, `log append`, `commit`, `ext run`) and report `after_action` failures visibly while preserving successful mutation receipts.
  - In `cmd_ext_run()`, validate command existence (`core.15d`), wrap unexpected handler exceptions, `SystemExit`, and JSON encoding errors (such as oversized integers) into `ExtensionError` inside the trusted `sys.path`/stdout guard (so exception formatting cannot escape), coerce primitive subclasses (`str`/`int`/`float`/`bool`) to plain built-ins while rejecting cyclic values, duplicate stringified dict keys, and non-finite floats (`NaN`/`Infinity`), skip text line formatting in `--json` mode, and normalize return values to strict ASCII JSON (`allow_nan=False`) or sanitized text. `[Intent]` `[Tested: test_cli_ext_opt_in_impersonation_and_lifecycle]` `[Tested: test_cli_ext_guards_isolation_and_serialization]` `[Tested: test_cli_ext_callback_system_exit_containment]`
- **Ruled out:** Auto-loading all installed `sk8r.extensions` entry points, scanning CWD/`project_root` for untrusted `.dist-info` packages, reading extension module names from untrusted repo `sk8r.toml`, or letting extension exceptions/non-finite floats corrupt `--json` output.
- **Limits & failure modes:** Entry points passed to `--ext` execute installed Python code in the active environment by explicit user opt-in (use the installed `sk8r` script or `python -P -m sk8r` inside untrusted directories for full interpreter-level isolation); callers must pass `--` before extension command arguments that start with `-` (`sk8r --ext demo ext run cmd -- --flag`).

### CLI-D7: Commands that keep private files private

- **Where:** `commands/setup.py` (`follows_local_setup`, `resolve_setup_mode`, `cmd_setup_plan`), `commands/commit.py` (`cmd_commit`), `app.py` (`build_project`).
- **Problem:** Record commands forgot a local setup, `sk8r commit` accepted a staged `.env`, and `setup plan` didn't show what it would share.
- **Chosen design:** `context`, `log`, `pulse` and `handoff` follow a saved local setup (`SETUP-D7` in the [setup doc](core/setup.md)). `commit` refuses files that Doctor's rules call private, staged or passed with `--path`, in the dry run too. It checks again after extension checks, which could have staged something. Removing a private file stays allowed. `setup plan` prints the contents of shared files, says when a file has characters the terminal hides, and gives the exact text with `--json`. `[Intent]` `[Tested: test_commit_refuses_private_files_and_allows_removing_them]` `[Tested: test_saved_local_setup_wins_until_project_setup_switches_it_off]` `[Tested: test_setup_plan_shows_exact_contents_of_shared_files]`
- **Ruled out:** Making `commit` and `undo restore` follow a saved local setup. Both refuse local mode, so they would stop working for anyone who keeps private notes. A flag to override the refusal, because Git itself already does that job.
- **Limits & failure modes:** Plain `git commit` isn't checked. If `sk8r.toml` can't be read, `commit` treats handoffs as private.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `_add_common_flags` | Group and leaf subparsers register shared flags with `default=argparse.SUPPRESS` | Lets global flags appear before, between, or after subcommands (e.g. `sk8r --json setup plan` or `sk8r setup --json plan`) without nested parser defaults clobbering earlier flags |
| Q2 | `dispatch` | Dispatches `docs` subcommands before calling `build_project()`, rejecting `--ext` if passed | Offline documentation inspection (`sk8r docs list` / `read`) must work from any directory without resolving a project state folder or importing extensions |
| Q3 | `build_project` | Validates `args.project.is_dir()`, resolves setup mode via `resolve_setup_mode()` when `command == "setup"`, follows a saved local setup for `context`, `log`, `pulse` and `handoff`, and uses `bool(args.local)` otherwise | Fails closed with exit `2` before creating folders on mistyped `--project` paths, and stays the single source of truth for rejecting `--local` + `--mode project` and keeping `Project.state_dir`, `SetupEngine`, and `RecordsStore` aligned in local mode even when `--mode local` is passed without `--local` |
| Q4 | `cmd_pulse_set` | Calls `records.read_pulse()` after `records.update_pulse()` | Emits the concise formatted Pulse summary line in text mode and returns the normalized `PulseState` (including any consistency warnings) plus `record_id` in `--json` mode |
| Q5 | `_add_common_flags` | Uses distinct `dest` names (`ext`, `_ext_1`, `_ext_2`) per parser depth, merges them in `_CliArgumentParser.parse_known_args()`, and parses `ext run` via `_ExtSubParser` to handle `--` pass-through and intermixed flags | Standard `argparse` overwrites `namespace.ext` across subparsers and mishandles intermixed flags and literal `--` arguments on Python 3.11; root-only merging and `_ExtSubParser` keep behavior identical across Python 3.11–3.14 |
| Q6 | `load_requested_extensions` | Runs with `strict=True` for all commands except `ext list` (`strict=False` for load/register failures, still strict for missing/ambiguous names) | Prevents broken extensions from silently dropping guards/steps during `setup`, `doctor`, `commit`, or `ext run`, while letting `ext list` report isolated failures alongside loaded extensions and exit `1` |

## Verification & honest gaps

**Proven in `tests/test_cli.py`, `tests/test_cli_guards.py`, `tests/test_cli_commit.py`, `tests/test_cli_ext.py`, `tests/test_cli_ext_guards.py`, and `tests/test_docs_sync.py`:**

- `test_cli_global_flags_and_json_output` — global flags in multiple positions (including later `--project` overriding earlier `--project`), `docs list/read`, `setup plan/check/apply` (`--dry-run` and `--yes`), `doctor --quick`, `status`, `pulse set/read` (including clear flags), and `log append/read` in JSON mode.
- `test_cli_text_output_sanitization_and_local_mode_isolation` — plain-text output, sanitization of ANSI escapes in live input and hostile persisted `log.md` timestamps / `history.jsonl` record IDs, unhealthy `doctor` exit `1`, `--local` and `--mode local` isolation keeping `project_root` empty, `--local` fail-closed `UnsafePathError` without `.git`/`--state-dir`, and `--local undo restore --yes` failing closed without deleting project files from a shared state dir.
- `test_cli_setup_confirmation_and_failure_exit_codes` — abbreviated flags `--y`/`--a` rejected with exit `2` before mutation, unconfirmed `setup apply` exiting `2` with `ConfirmationRequiredError` (`core.08b`), `--expect-digest` mismatch failing closed with exit `1` (`SetupDriftError`), and `setup apply --yes` returning exit `1` with `"ok": false` and non-empty `"failures"` when a registered step fails.
- `test_cli_undo_confirmation_and_plan_digest_pinning` — empty-history `undo restore --yes` exiting `0`, unconfirmed `undo restore` exiting `2`, `--dry-run` making zero edits, `--expect-digest` rejecting both bad digests and working-tree drift where a skipped `TODO.md` becomes newly actionable after preview (`UndoError`, `core.20k`), and matching `plan_digest` restoring clean writes while leaving human-edited files intact.
- `test_cli_commit_guards_merge_nested_and_path_scoped` — non-Git rejection, `--local commit` and nested `--project` fail-closed `UnsafePathError` (`core.09d`), pending `MERGE_HEAD` rejection (`core.10f`), existing and deleted directory `--path` rejection (`CliUsageError`), mixed untracked+ignored `--path` rejection (`GitError`) leaving index clean, unborn custom branch reporting (`sample`), empty/NUL message and control-char identity exit `2`, path traversal rejection, empty staged commit warning & `GitError`, `--y` abbreviation rejection, unconfirmed `ConfirmationRequiredError` (`core.08b`), `--dry-run` precedence, path-scoped commit preserving unrelated staged/unstaged files with post-commit `staged` refresh and custom identity, staged commit, and ANSI sanitization in plain text.
- `test_cli_ext_opt_in_impersonation_and_lifecycle` — real temp-dir `.dist-info/entry_points.txt` discovery with duplicate `sys.path` deduplication plus repo-local impersonator and helper planted in CWD/`project_root` proving unrequested `poison` is never imported (marker file absent) and factory load, lazy callback imports, and custom object `__str__` result serialization all ignore repo-local impersonators under `python -m sk8r`, stray handler/`__str__` `print()` isolated off `--json` stdout/stderr, explicit `--ext demo` loading into `ext list`/`ext run`/`setup apply`/`doctor` (non-`--quick` `D01` check), Python 3.11+ intermixed flags and literal `--` pass-through, and fail-closed `before_action` blocking `commit`, `pulse set`, `log append`, and `undo restore`.
- `test_cli_ext_guards_isolation_and_serialization` — multi-position `--ext` accumulation, Python 3.11–3.14 `ext run` intermixed and literal `--` parsing, `--ext` rejection on offline `docs`, control-char `--ext` exit `2`, missing `--ext` failing before loading earlier extensions, ambiguous/mismatched-name/broken-`api_version`/`ImportError`/`SystemExit` fail-closed handling and `ext list` failure isolation, immutable tuple `before_action` payloads, unknown command `core.15d`, `ext run` error/`SystemExit`/`NaN`/cycle/oversized-int/duplicate-key wrapping as `ExtensionError`, noisy handler stdout isolation on both success and error under `--json`, and visible `after_action` failure reporting.
- `test_cli_ext_callback_system_exit_containment` — proves `sys.exit(0)` inside `before_action`, `after_action`, `doctor` check `E01` (even when passed inside a non-tuple `deque` container), and `setup` step callbacks is contained as `ExtensionError`/broken finding/step failure without silent exit `0`, while preserving committed `after_action` mutation receipts.
- `test_cli_error_exit_codes` — invalid doc topic traversal (`2`), missing doc topic (`1`), `status` outside a Git repo (`1` with `NotAGitRepositoryError`), conflicting `--local` + `--mode project` (`2`), no-op `pulse set` (`2`), `log read --limit 0` (`2`), missing or non-directory `--project` failing closed (`2`, `CliUsageError`) without creating folders, non-UTF-8 `PYTHONIOENCODING=cp1252` `log append` exiting `0` (not `2`) with persistence intact, and `python -m sk8r --version` (`0`).
- `test_code_docs_symbol_maps_stay_bidirectionally_in_sync` — verifies every public symbol in `src/sk8r/cli/*.py` and `src/sk8r/core/**` is mapped in its companion doc and every cited decision/quirk exists.

**Remaining untested or best-effort edges:**

- `setup apply --allow-external` requires an extension step targeting an external path, which has no built-in core step and is verified at the core layer in `tests/test_setup_connection.py`.
- Installed console script entrypoint (`sk8r`) execution from an installed wheel environment (wheel metadata and `python -m sk8r` are verified; console script wrapper generation is handled by `setuptools`).
- `argparse` error formatting with `--json` (falls back to standard `argparse` stderr usage text and exit `2`).
