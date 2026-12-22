# CLI Entry Point (`sk8r.cli`)

## Summary

`sk8r.cli` provides a thin, zero-dependency stdlib CLI over `sk8r.core.project.Project` and `sk8r.docs`, exposed via `[project.scripts] sk8r = "sk8r.cli:main"` and `python -m sk8r`.

It keeps `sk8r.core` completely untouched and independent of terminal frameworks or AI clients: every mutating workflow delegates confirmation, locking, drift detection, and local-mode isolation directly to `Project`, emits sanitized terminal text or pure-ASCII JSON, and returns deterministic exit codes.

**Layout:** Package (`cli/`) divided by domain — exit codes and CLI usage error (`models.py`), pure `argparse` tree (`parser.py`), text/JSON output and model serializers (`format.py`), read-only inspection and offline docs (`inspect_cmds.py`), setup lifecycle (`setup_cmds.py`), Pulse and log commands (`records_cmds.py`), undo commands (`undo_cmds.py`), and exit-code dispatch (`app.py`), plus `src/sk8r/__main__.py`.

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
        code = main([*common, "setup", "apply", "--yes"])
    assert code == EXIT_OK
    assert json.loads(buf.getvalue())["applied_count"] == 3

    buf = io.StringIO()
    with redirect_stdout(buf):
        code = main([*common, "pulse", "set", "--next", "Check train times"])
    assert code == EXIT_OK
    assert json.loads(buf.getvalue())["next_step"] == "Check train times"
```

## Reading order & file guide

Read the eight implementation files (plus `src/sk8r/__main__.py`) in this order:

1. `models.py` — Exit-code constants (`EXIT_OK`, `EXIT_ERROR`, `EXIT_USAGE`) and `CliUsageError`. Pure constants/exception with zero I/O (`CLI-D1`, `CLI-D4`).
2. `parser.py` — Pure stdlib `argparse` tree (`build_parser()`). Registers position-independent global flags (`--project`, `--state-dir`, `--local`, `--json`) and disables flag prefix abbreviation (`allow_abbrev=False`) across every parser (`CLI-D1`, `CLI-D2`, `CLI-D3`, `Q1`).
3. `format.py` — Pure output helpers (`emit_output()`, `emit_error()`, `sanitize_lines()`), `undo_plan_digest()`, and core-model-to-dict serializers (`*_to_dict()`). Sanitizes every human-readable text line by default (`sanitize=True`), falls back cleanly on non-UTF-8 streams, and emits pure-ASCII JSON (`ensure_ascii=True`) (`CLI-D2`, `CLI-D3`, `CLI-D4`).
4. `inspect_cmds.py` *(strictly read-only boundary)* — `cmd_doctor()`, `cmd_status()`, `cmd_docs_list()`, and `cmd_docs_read()`. Never mutates disk; `docs` commands bypass `Project` construction completely (`CLI-D1`, `Q2`).
   - **Verify:** `test_cli_global_flags_and_json_output`, `test_cli_text_output_sanitization_and_local_mode_isolation`.
5. `setup_cmds.py` *(high-stakes safety boundary)* — `resolve_setup_mode()`, `cmd_setup_plan()`, `cmd_setup_check()`, and `cmd_setup_apply()`.
   - **Invariants:** Rejects `--local` combined with `--mode project`; checks `--expect-digest` against `plan.plan_digest` (`SetupDriftError`); never bypasses `SetupEngine.apply_setup()` confirmation (`--yes` / `--dry-run`) or `--allow-external` gates (`CLI-D3`, `Q3`).
   - **Verify:** `test_cli_setup_confirmation_and_failure_exit_codes`, `test_cli_text_output_sanitization_and_local_mode_isolation`.
6. `records_cmds.py` — `cmd_pulse_read()`, `cmd_pulse_set()`, `cmd_log_read()`, and `cmd_log_append()`. Rejects empty `pulse set` calls and `log read --limit < 1` with `CliUsageError` before touching disk (`CLI-D3`, `CLI-D4`, `Q4`).
7. `undo_cmds.py` *(high-stakes safety boundary)* — `cmd_undo_list()`, `cmd_undo_preview()`, and `cmd_undo_restore()`.
   - **Invariants:** Refuses `undo restore` in `--local` mode (`UnsafePathError`, `core.09d`) so project files stay untouched; checks `--expect-digest` against `undo_plan_digest(plan)` (`UndoError`, `core.20k`), binding both `history_digest` and the reviewed actionable item decisions; delegates confirmation (`--yes` / `--dry-run`), backup verification, and human-edit protection directly to `UndoStore.apply_undo()` (`CLI-D3`).
   - **Verify:** `test_cli_undo_confirmation_and_plan_digest_pinning`, `test_cli_text_output_sanitization_and_local_mode_isolation`.
8. `app.py` — `build_project()`, `dispatch()`, and `main()`. Rejects missing or non-directory `--project` paths with `CliUsageError` before constructing `Project`, converts `argparse` `SystemExit` to `int` exit codes, and translates `ConfirmationRequiredError`, `Sk8rError`, `CliUsageError`, and `OSError` deterministically without misclassifying `UnicodeError` as usage (`CLI-D1`, `CLI-D3`, `CLI-D4`, `Q2`, `Q3`).

External callers import the public API (`CliUsageError`, `EXIT_ERROR`, `EXIT_OK`, `EXIT_USAGE`, `build_parser`, `main`) from `sk8r.cli` (`__init__.py`) or invoke `python -m sk8r` (`src/sk8r/__main__.py`).

## Commands

| Command | Action | Underlying core API |
| --- | --- | --- |
| `sk8r setup plan` | Preview setup actions without writing (`--guard` defaults to `strict`) | `Project.setup.plan_setup` |
| `sk8r setup check` | Exit `0` when up to date, `1` when actions or failures remain | `Project.setup.plan_setup` |
| `sk8r setup apply` | Apply setup actions (`--yes` unless `--dry-run` or empty; optional `--expect-digest`) | `Project.setup.apply_setup` |
| `sk8r doctor [--quick]` | Run read-only health checks; exit `1` if broken findings exist | `Project.doctor.run` |
| `sk8r status` | Show Git worktree root, branch, HEAD, and status counts | `Project.git()` |
| `sk8r docs list` | List packaged offline doc topics | `sk8r.docs.list_topics` |
| `sk8r docs read <topic>` | Read a packaged offline doc topic | `sk8r.docs.read` |
| `sk8r pulse read\|set` | Read or update `TODO.md` Pulse (`--in-progress`/`--clear-in-progress`, `--next`/`--clear-next`) | `Project.records()` |
| `sk8r log read\|append` | Read tail (`--limit >= 1`) or append an entry to `log.md` | `Project.records()` |
| `sk8r undo list\|preview\|restore` | Inspect undo history, preview, or restore (`--yes` unless `--dry-run` or empty; optional `--expect-digest`; blocked in `--local` mode) | `Project.undo` |

Global flags (`--project`, `--state-dir`, `--local`, `--json`) are accepted before, between, or after subcommands.

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `EXIT_OK` | `models.py` | CLI-D4 |
| `EXIT_ERROR` | `models.py` | CLI-D4 |
| `EXIT_USAGE` | `models.py` | CLI-D4 |
| `CliUsageError` | `models.py` | CLI-D4 |
| `build_parser` | `parser.py` | CLI-D1, CLI-D2, CLI-D3, Q1 |
| `_add_common_flags` | `parser.py` | CLI-D2, Q1 |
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
| `undo_plan_to_dict` | `format.py` | CLI-D2, CLI-D3 |
| `undo_result_to_dict` | `format.py` | CLI-D2, CLI-D4 |
| `cmd_doctor` | `inspect_cmds.py` | CLI-D1, CLI-D2, CLI-D4 |
| `cmd_status` | `inspect_cmds.py` | CLI-D1, CLI-D2 |
| `cmd_docs_list` | `inspect_cmds.py` | CLI-D1, CLI-D2, Q2 |
| `cmd_docs_read` | `inspect_cmds.py` | CLI-D1, CLI-D2, CLI-D4, Q2 |
| `resolve_setup_mode` | `setup_cmds.py` | CLI-D3, Q3 |
| `cmd_setup_plan` | `setup_cmds.py` | CLI-D3 |
| `cmd_setup_check` | `setup_cmds.py` | CLI-D3, CLI-D4 |
| `cmd_setup_apply` | `setup_cmds.py` | CLI-D3, CLI-D4, Q3 |
| `cmd_pulse_read` | `records_cmds.py` | CLI-D1, CLI-D2 |
| `cmd_pulse_set` | `records_cmds.py` | CLI-D3, CLI-D4, Q4 |
| `cmd_log_read` | `records_cmds.py` | CLI-D2, CLI-D4 |
| `cmd_log_append` | `records_cmds.py` | CLI-D2, CLI-D3 |
| `cmd_undo_list` | `undo_cmds.py` | CLI-D2, CLI-D3 |
| `cmd_undo_preview` | `undo_cmds.py` | CLI-D2, CLI-D3 |
| `cmd_undo_restore` | `undo_cmds.py` | CLI-D3, CLI-D4 |
| `build_project` | `app.py` | CLI-D1, CLI-D3, Q2, Q3 |
| `dispatch` | `app.py` | CLI-D1, Q2 |
| `main` | `app.py` | CLI-D1, CLI-D4 |

## Conscious decisions

### CLI-D1: Thin domain-aligned stdlib package outside `sk8r.core`

- **Where:** `models.py`, `parser.py`, `format.py`, `inspect_cmds.py`, `setup_cmds.py`, `records_cmds.py`, `undo_cmds.py`, `app.py`, `__init__.py`, `src/sk8r/__main__.py`.
- **Problem:** Users and scripts need a runnable `sk8r` CLI over `sk8r.core` without introducing runtime dependencies, polluting `sk8r.core` with terminal I/O, or coupling the package to any AI client.
- **Chosen design:** Use stdlib `argparse` and `json` only under `src/sk8r/cli/`, mirroring `sk8r.core`'s domain layout (models, parser, format, inspection/docs, setup, records, undo, app) so every module stays focused on one job and under 300 lines. Reuse `Project` as the single composition root via `build_project()` while letting `docs` commands dispatch directly to `sk8r.docs` without initializing a workspace. `[Intent]` `[Tested: test_cli_global_flags_and_json_output]`
- **Ruled out:** Third-party CLI frameworks (`click`/`typer`), placing CLI parsing inside `sk8r.core`, or splitting commands into `read_cmds`/`write_cmds` where read subcommands (`pulse read`, `log read`, `undo list`, `undo preview`) end up inside a write module.
- **Limits & failure modes:** No shell completion or AI-client truck subcommands in `v0.3.0`; interactive chat workflows remain separate from this CLI.

### CLI-D2: Position-independent global flags and sanitized, encoding-safe text/JSON output

- **Where:** `parser.py` (`build_parser`, `_add_common_flags`), `format.py` (`emit_output`, `emit_error`, `sanitize_lines`, `*_to_dict`), `inspect_cmds.py` (`cmd_docs_list`, `cmd_docs_read`).
- **Problem:** Users place flags like `--json`, `--project`, `--state-dir`, or `--local` before, between, or after subcommands; untrusted on-disk data (including `log.md` timestamps and `history.jsonl` record IDs) can contain ANSI escapes or bidi overrides; and non-UTF-8 terminals (such as Windows `cp1252` pipes) can raise `UnicodeEncodeError` after a write already succeeded.
- **Chosen design:**
  - Attach shared flags to root, group, and leaf subparsers using `argparse.SUPPRESS` on nested parsers (`Q1`).
  - Sanitize every complete human-readable text line inside `emit_output()` by default (`sanitize=True`) and every error line in `emit_error()` via `sanitize_display_text()`, while passing `sanitize=False` only for trusted repo-packaged docs in `cmd_docs_list()` and `cmd_docs_read()`.
  - Serialize `--json` payloads with `ensure_ascii=True` so C0/C1 controls, bidi overrides, and non-ASCII characters are safely escaped as ASCII `\uXXXX` sequences, and write text streams through `_write_text()` with `errors="replace"` fallback on `UnicodeEncodeError`. `[Intent]` `[Tested: test_cli_global_flags_and_json_output]` `[Tested: test_cli_text_output_sanitization_and_local_mode_isolation]` `[Tested: test_cli_error_exit_codes]`
- **Ruled out:** Per-field manual sanitization (easy to miss persisted fields like `timestamp` or `record_id`), `ensure_ascii=False` (passes raw bidi/C1 bytes and breaks `cp1252` stdout), or requiring global flags strictly before the first subcommand.
- **Limits & failure modes:** `argparse` usage errors print plain text to stderr even when `--json` is passed.

### CLI-D3: Non-interactive fail-closed confirmation, digest pinning, and local-mode isolation

- **Where:** `parser.py` (`build_parser`), `format.py` (`undo_plan_digest`, `undo_plan_to_dict`), `setup_cmds.py` (`resolve_setup_mode`, `cmd_setup_plan`, `cmd_setup_check`, `cmd_setup_apply`), `undo_cmds.py` (`cmd_undo_preview`, `cmd_undo_restore`), `records_cmds.py` (`cmd_pulse_set`, `cmd_log_append`), `app.py` (`build_project`).
- **Problem:** Scripted or agent-invoked CLI runs must never block on interactive `input()` prompts, must never let abbreviated flags (`--y`, `--a`) grant approval, must not silently create directories for a mistyped `--project` path, must prevent `--local` operations from mutating `project_root` (even via shared undo history), and should allow callers to pin an exact previewed action set across separate preview and apply invocations.
- **Chosen design:**
  - Require `--project` to point to an existing directory in `build_project()` (`CliUsageError`, exit `2`) before constructing `Project`, so mistyped paths fail closed without creating directories or state (`Q3`). `[Intent]` `[Tested: test_cli_error_exit_codes]`
  - Disable `argparse` prefix abbreviation (`allow_abbrev=False`) on the root parser and every subparser so `--y` and `--a` fail with exit `2` before any mutation. `[Intent]` `[Tested: test_cli_setup_confirmation_and_failure_exit_codes]`
  - Keep every mutating command non-interactive and fail-closed: `cmd_setup_apply()` forwards `confirmed=args.yes`, `dry_run=args.dry_run`, and `allow_external=args.allow_external` to `SetupEngine.apply_setup()`, and `cmd_undo_restore()` forwards `confirmed=args.yes` and `dry_run=args.dry_run` to `UndoStore.apply_undo()`. Both accept an optional `--expect-digest` matched against `plan.plan_digest` (`SetupDriftError`, `core.22a`) or `undo_plan_digest(plan)` (`UndoError`, `core.20k`), with `undo_plan_digest()` hashing `plan.history_digest`, every item's `(record_id, relative_path, kind, will_undo, reason)`, and damaged records so newly actionable or newly skipped files between preview and restore are rejected. `[Intent]` `[Tested: test_cli_setup_confirmation_and_failure_exit_codes]` `[Tested: test_cli_undo_confirmation_and_plan_digest_pinning]`
  - Propagate `local_mode` into `Project(...)` for both `--local` and `--mode local` (`Q3`), and fail closed in `cmd_undo_restore()` with `UnsafePathError` (`core.09d`) whenever `project.local_mode` is `True` so `--local undo restore` can never modify or delete project files from a shared state folder. `[Intent]` `[Tested: test_cli_text_output_sanitization_and_local_mode_isolation]`
- **Ruled out:** Interactive `y/N` prompts in `v0.3.0`, allowing `argparse` flag abbreviation on approval flags, silently `mkdir`-ing mistyped `--project` paths, pinning undo only to `history_digest` (misses files whose working-tree state changed between preview and restore), or letting `--local undo restore` touch project files.
- **Evidence:** `test_cli_setup_confirmation_and_failure_exit_codes` and `test_cli_undo_confirmation_and_plan_digest_pinning` prove unconfirmed apply/restore and `--y`/`--a` abbreviations exit `2` without writing, `--expect-digest` mismatches (including a skipped `TODO.md` becoming newly actionable after preview) exit `1` without writing, `--dry-run` writes nothing, `--yes` applies safely while leaving human-edited files intact, and `setup apply` exits `1` (`"ok": false`) on non-empty `plan.failures`. `test_cli_text_output_sanitization_and_local_mode_isolation` proves `--local` and `--mode local` keep `project_root` empty and `--local undo restore --yes` fails closed without touching prior project files. `[Tested: test_cli_setup_confirmation_and_failure_exit_codes]` `[Tested: test_cli_undo_confirmation_and_plan_digest_pinning]` `[Tested: test_cli_text_output_sanitization_and_local_mode_isolation]`
- **Limits & failure modes:**
  - When `--expect-digest` is omitted, both `setup apply` and `undo restore` re-plan immediately before applying (locking still protects against concurrent writes during apply, but changes between an earlier preview and the apply invocation are not rejected unless `--expect-digest` is passed).
  - `--guard` defaults to `"strict"` on `setup plan`, `setup check`, and `setup apply`, matching `SetupEngine.plan_setup()`; running `setup check` or `setup apply` without `--guard` on an existing `"soft"` or `"off"` project proposes tightening it back to `"strict"`.

### CLI-D4: Deterministic exit codes and structured error reporting

- **Where:** `models.py` (`EXIT_OK`, `EXIT_ERROR`, `EXIT_USAGE`, `CliUsageError`), `app.py` (`main`), `format.py` (`emit_error`, `setup_result_to_dict`, `undo_result_to_dict`), `inspect_cmds.py` (`cmd_doctor`, `cmd_docs_read`), `setup_cmds.py` (`cmd_setup_check`, `cmd_setup_apply`), `records_cmds.py` (`cmd_pulse_set`, `cmd_log_read`), `undo_cmds.py` (`cmd_undo_restore`).
- **Problem:** Shell scripts, CI checks, and AI agents need predictable exit codes distinguishing healthy runs from domain/health failures and usage/confirmation rejections — without catching `UnicodeError` (a `ValueError` subclass) as a usage error after a write succeeds.
- **Chosen design:**
  - `EXIT_OK` (`0`): command succeeded (including healthy `doctor`, up-to-date `setup check`, and completed `undo restore` runs — even partial restores where human-edited files are intentionally left untouched; callers inspect `left_count` and `damaged` in JSON).
  - `EXIT_ERROR` (`1`): `doctor` found `broken` items, `setup check` found pending actions or failures, `setup apply` had non-empty `plan.failures`, or a domain/I/O error (`Sk8rError`, `OSError`) occurred.
  - `EXIT_USAGE` (`2`): invalid CLI usage (`argparse` errors converted from `SystemExit` to `int`, missing or non-directory `--project`, conflicting `--local` + `--mode project`, empty `pulse set`, `log read --limit < 1`, invalid doc topic `CliUsageError`) or `ConfirmationRequiredError`.
  - Catch `CliUsageError` rather than bare `ValueError` in `main()`, and write errors to `stderr` via `emit_error()` with `"message_id"` included in JSON whenever a `Sk8rError` carries one. `[Intent]` `[Tested: test_cli_error_exit_codes]` `[Tested: test_cli_setup_confirmation_and_failure_exit_codes]` `[Tested: test_cli_undo_confirmation_and_plan_digest_pinning]` `[Tested: test_cli_text_output_sanitization_and_local_mode_isolation]`
- **Ruled out:** Catching bare `ValueError` (swallows `UnicodeEncodeError`/`UnicodeDecodeError` as exit `2`), exiting `0` when `setup apply` has `plan.failures`, or printing errors to `stdout`.
- **Limits & failure modes:** Unhandled unexpected runtime exceptions propagate with Python's default traceback rather than being swallowed.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `_add_common_flags` | Group and leaf subparsers register shared flags with `default=argparse.SUPPRESS` | Lets global flags appear before, between, or after subcommands (e.g. `sk8r --json setup plan` or `sk8r setup --json plan`) without nested parser defaults clobbering earlier flags |
| Q2 | `dispatch` | Dispatches `docs` subcommands before calling `build_project()` | Offline documentation inspection (`sk8r docs list` / `read`) must work from any directory without resolving or validating a project state folder |
| Q3 | `build_project` | Validates `args.project.is_dir()`, resolves setup mode via `resolve_setup_mode()` when `command == "setup"`, and uses `bool(args.local)` otherwise | Fails closed with exit `2` before creating folders on mistyped `--project` paths, and stays the single source of truth for rejecting `--local` + `--mode project` and keeping `Project.state_dir`, `SetupEngine`, and `RecordsStore` aligned in local mode even when `--mode local` is passed without `--local` |
| Q4 | `cmd_pulse_set` | Calls `records.read_pulse()` after `records.update_pulse()` | Emits the concise formatted Pulse summary line in text mode and returns the normalized `PulseState` (including any consistency warnings) plus `record_id` in `--json` mode |

## Verification & honest gaps

**Proven in `tests/test_cli.py`, `tests/test_cli_guards.py`, and `tests/test_docs_sync.py`:**

- `test_cli_global_flags_and_json_output` — global flags in multiple positions (including later `--project` overriding earlier `--project`), `docs list/read`, `setup plan/check/apply` (`--dry-run` and `--yes`), `doctor --quick`, `status`, `pulse set/read` (including clear flags), and `log append/read` in JSON mode.
- `test_cli_text_output_sanitization_and_local_mode_isolation` — plain-text output, sanitization of ANSI escapes in live input and hostile persisted `log.md` timestamps / `history.jsonl` record IDs, unhealthy `doctor` exit `1`, `--local` and `--mode local` isolation keeping `project_root` empty, `--local` fail-closed `UnsafePathError` without `.git`/`--state-dir`, and `--local undo restore --yes` failing closed without deleting project files from a shared state dir.
- `test_cli_setup_confirmation_and_failure_exit_codes` — abbreviated flags `--y`/`--a` rejected with exit `2` before mutation, unconfirmed `setup apply` exiting `2` with `ConfirmationRequiredError` (`core.08b`), `--expect-digest` mismatch failing closed with exit `1` (`SetupDriftError`), and `setup apply --yes` returning exit `1` with `"ok": false` and non-empty `"failures"` when a registered step fails.
- `test_cli_undo_confirmation_and_plan_digest_pinning` — empty-history `undo restore --yes` exiting `0`, unconfirmed `undo restore` exiting `2`, `--dry-run` making zero edits, `--expect-digest` rejecting both bad digests and working-tree drift where a skipped `TODO.md` becomes newly actionable after preview (`UndoError`, `core.20k`), and matching `plan_digest` restoring clean writes while leaving human-edited files intact.
- `test_cli_error_exit_codes` — invalid doc topic traversal (`2`), missing doc topic (`1`), `status` outside a Git repo (`1` with `NotAGitRepositoryError`), conflicting `--local` + `--mode project` (`2`), no-op `pulse set` (`2`), `log read --limit 0` (`2`), missing or non-directory `--project` failing closed (`2`, `CliUsageError`) without creating folders, non-UTF-8 `PYTHONIOENCODING=cp1252` `log append` exiting `0` (not `2`) with persistence intact, and `python -m sk8r --version` (`0`).
- `test_code_docs_symbol_maps_stay_bidirectionally_in_sync` — verifies every public symbol in `src/sk8r/cli/*.py` and `src/sk8r/core/**` is mapped in its companion doc and every cited decision/quirk exists.

**Remaining untested or best-effort edges:**

- `setup apply --allow-external` requires an extension step targeting an external path, which has no built-in core step and is verified at the core layer in `tests/test_setup_connection.py`.
- Installed console script entrypoint (`sk8r`) execution from an installed wheel environment (wheel metadata and `python -m sk8r` are verified; console script wrapper generation is handled by `setuptools`).
- `argparse` error formatting with `--json` (falls back to standard `argparse` stderr usage text and exit `2`).
