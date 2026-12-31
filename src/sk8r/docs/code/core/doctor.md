# Core Doctor (`sk8r.core.doctor`)

## Summary

`sk8r.core.doctor` runs strictly read-only health, integrity, hook-state, and private-file leak checks against a project and its state folder, grouping findings into `broken` (must fix) and `tidy` (worth cleaning up) with a fast `quick=True` mode.

It is strictly provider-independent: core checks cover Git, `sk8r.toml`, `TODO.md`/`log.md`, staged, tracked, unignored and previously committed private files, six-state hook health, locks/unfinished writes, and undo history/backups, while AI-client adapters ("trucks") and extensions plug in custom checks through `CoreConnection.checks()`.

**Layout:** Package (`doctor/`) split by diagnostic domain — pure report/finding models (`models.py`), private-name rules (`private_names.py`), private-file checks (`private_files.py`), six-state hook classifier (`hooks.py`), read-only repo/config/records checks (`checks.py`), state/lock/recovery/undo checks (`state.py`), and the `Doctor` orchestrator (`engine.py`).

## Minimal runnable example

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.core.doctor import Doctor
from sk8r.core.setup import SetupEngine

with TemporaryDirectory() as folder:
    root = Path(folder) / "day-trip"
    root.mkdir()
    state = Path(folder) / "state"
    engine = SetupEngine(root, state_dir=state)
    plan = engine.plan_setup(mode="project", project_name="day-trip")
    engine.apply_setup(plan, confirmed=True)

    report = Doctor(root, state_dir=state).run(quick=True)
    assert report.is_healthy
    print(*report.format_lines(), sep="\n")
```

## Reading order & file guide

Read the seven implementation files in this order:

1. `models.py` — `VALID_DOCTOR_GROUPS` (`broken`, `tidy`), `VALID_HOOK_STATES` (`working`, `absent`, `disabled`, `untrusted`, `failed`, `stale`), and frozen dataclasses (`DoctorFinding`, `HookSpec`, `HookStatus`, `DoctorReport`). Pure data shapes; `format_lines()` sanitizes all display text (`Q1`).
2. `private_names.py` and `private_files.py` *(high-stakes leak detector)* — the first decides whether a path is private (`is_private_file_path()`, `PrivacyRules`); the second turns staged, unignored, tracked and earlier-commit paths into findings.
   - **Invariants:** Catches staged (`private.staged`) and already-tracked (`private.tracked`) secrets and `*.local.*` files while producing zero false positives on deliberately shared sanitized configs (`.env.example`, `.env.sample`, `.env.template`, `secrets.example.json`, `sk8r.toml`, `pyproject.toml`, `AGENTS.md`) (`DOC-D4`, `Q4`).
   - **Safe edit boundaries:** Adding new private filename patterns or template markers is safe when paired with positive and negative tests; never match `sk8r.toml` or `.example`/`.sample`/`.template` files.
   - **Verify:** `test_staged_and_tracked_private_files_detected_with_zero_false_positives_on_sanitized_configs`.
3. `hooks.py` — `classify_hook()` and `check_hooks()`, classifying provider-independent `HookSpec` descriptors into the exact six states (`working`, `absent`, `disabled`, `untrusted`, `failed`, `stale`) (`DOC-D3`, `Q3`).
4. `checks.py` *(high-stakes read-only boundary)* — `MAX_DOCTOR_PLAN_BYTES`, `check_git_repo()`, `check_settings_file()`, and `check_records_readonly()`.
   - **Invariants:** Zero disk writes anywhere in `project_root`, `.git`, or `state_dir` — uses `parse_pulse_block()`/`collect_pulse_warnings()` directly instead of `RecordsStore.read_pulse()` (which writes `pulse_notices.json`) and never creates lockfiles (`DOC-D1`, `Q2`).
   - **Safe edit boundaries:** Adding new read-only checks is safe; never call any `SafeFileWriter` mutating method or `RecordsStore.read_pulse()`.
   - **Verify:** `test_doctor_is_strictly_read_only_and_separates_broken_from_tidy_and_quick_mode`.
5. `state.py` — `check_state_and_undo()` checks state paths, lock diagnostics, unfinished writes, and undo history. It reports unresolved recovery markers as `undo.unresolved_recovery` and leaves locks and markers in place.
6. `engine.py` — `Doctor`, the public facade orchestrating `quick` vs full runs and dispatching `CoreConnection.checks()` with per-check exception isolation (`DOC-D2`, `DOC-D5`, `Q5`).

External callers import the public API (`VALID_DOCTOR_GROUPS`, `VALID_HOOK_STATES`, `Doctor`, `DoctorFinding`, `DoctorNote`, `DoctorReport`, `HookSpec`, `HookStatus`) from `sk8r.core.doctor` (`__init__.py`).

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `VALID_DOCTOR_GROUPS` | `models.py` | DOC-D2 |
| `VALID_HOOK_STATES` | `models.py` | DOC-D3 |
| `DoctorFinding` | `models.py` | DOC-D2, Q1 |
| `DoctorNote` | `models.py` | DOC-D5 |
| `HookSpec` | `models.py` | DOC-D3 |
| `HookStatus` | `models.py` | DOC-D3 |
| `DoctorReport` | `models.py` | DOC-D2, Q1 |
| `is_sanitized_template_path` | `private_names.py` | DOC-D4, Q4 |
| `is_private_file_path` | `private_names.py` | DOC-D4, Q4 |
| `HANDOFF_FILE_RE` | `private_names.py` | DOC-D6 |
| `PrivacyRules` | `private_names.py` | DOC-D4, DOC-D6 |
| `privacy_rules` | `private_names.py` | DOC-D6, Q6 |
| `is_private_project_path` | `private_names.py` | DOC-D1, DOC-D4, DOC-D6 |
| `staged_private_paths` | `private_files.py` | DOC-D4, DOC-D6 |
| `check_unignored_private_files` | `private_files.py` | DOC-D6 |
| `check_private_history` | `private_files.py` | DOC-D6 |
| `check_staged_private_files` | `private_files.py` | DOC-D4, Q4 |
| `check_tracked_private_files` | `private_files.py` | DOC-D4, Q4 |
| `classify_hook` | `hooks.py` | DOC-D3, Q3 |
| `check_hooks` | `hooks.py` | DOC-D3, Q3 |
| `MAX_DOCTOR_PLAN_BYTES` | `checks.py` | DOC-D1 |
| `check_git_repo` | `checks.py` | DOC-D1, DOC-D2 |
| `check_settings_file` | `checks.py` | DOC-D1, DOC-D2, DOC-D7 |
| `check_records_readonly` | `checks.py` | DOC-D1, Q2 |
| `check_state_and_undo` | `state.py` | DOC-D1, DOC-D2 |
| `Doctor` | `engine.py` | DOC-D1, DOC-D2, DOC-D5 |
| `Doctor.run` | `engine.py` | DOC-D1, DOC-D2, DOC-D5, Q5 |

## Conscious decisions

### DOC-D1: Strictly read-only diagnostics with zero side effects

- **Where:** `checks.py`, `private_names.py`, `private_files.py`, `hooks.py`, `engine.py`.
- **Problem:** A health check that writes notice caches, creates state folders, or acquires write locks can mutate an already-fragile workspace or fail in read-only environments.
- **Chosen design:** Doctor never opens any file for writing, never calls `mkdir`, never creates lockfiles, runs Git queries under `GIT_OPTIONAL_LOCKS=0` (so stat-dirty committed files never rewrite `.git/index`), loads settings through a cloned `SettingsStore(catalogue=MessageCatalogue())` so a shared `connection.catalogue` is never mutated, refuses private-looking `plan`/`log` paths in `check_records_readonly()` (`records.private_path`, broken, with a `fix_hint` and without opening them — using strict record-read rules with `share_handoffs=False` and `allow_shared_patterns=()` and checking both configured text and resolved canonical path via `is_private_project_path()` so Windows path aliases like trailing spaces/dots, ADS, or 8.3 short names cannot bypass it), refuses non-regular `plan`/`log` targets (`records.non_regular`, broken, via `lstat()` before opening), and bypasses `RecordsStore.read_pulse()` (which persists `pulse_notices.json`) in favor of `handle.read(MAX_DOCTOR_PLAN_BYTES)` (`errors="replace"`) plus `sanitize_display_text()` before `collect_pulse_warnings()`. A plan that isn't UTF-8 is `records.plan_unreadable` (broken), never a missing Pulse. `[Tested: test_unreadable_plan_is_not_called_a_missing_pulse]` Symlink/reparse-point checks cover `project_root/sk8r.toml`, `state_dir/sk8r.toml`, `history.jsonl`, `history.last_good.jsonl`, and `backups_dir`, and a missing `history.jsonl` alongside `history.last_good.jsonl` is reported as `undo.missing_history` (`broken`). `[Intent]` `[Tested: test_doctor_is_strictly_read_only_and_separates_broken_from_tidy_and_quick_mode]` `[Tested: test_doctor_edge_cases_symlinks_truncation_sanitization_and_failures]`
- **Limits & failure modes:** Because Doctor does not acquire `WorkspaceLock`, a concurrent writer running at the exact same instant can produce a transient finding. `[Untested]`

### DOC-D2: Two finding groups (`broken` / `tidy`) plus `quick` mode

- **Where:** `models.py` (`VALID_DOCTOR_GROUPS`, `DoctorFinding`, `DoctorReport`), `checks.py`, `engine.py`.
- **Problem:** Multi-level severity scales (`info`, `warn`, `error`, `critical`) create ambiguity about whether work can continue, while running deep backup hash checks and full tracked-file scans on every chat start is unnecessarily slow.
- **Chosen design:** Every finding belongs to either `broken` (blocks `report.is_healthy`) or `tidy` (non-blocking cleanup). `quick=True` runs fast checks (`git.repo`, `config.settings`, `records.readonly`, `private.staged`, `private.unignored`, `hooks.status`, lock/unfinished scan) and skips `private.tracked`, `private.history`, deep undo history/backup SHA-256 verification, and extension checks. `[Intent]` `[Tested: test_doctor_is_strictly_read_only_and_separates_broken_from_tidy_and_quick_mode]`
- **Limits & failure modes:** Extension checks only run in full mode (`quick=False`).

### DOC-D3: Provider-independent six-state hook health classification

- **Where:** `models.py` (`VALID_HOOK_STATES`, `HookSpec`, `HookStatus`), `hooks.py` (`classify_hook`, `check_hooks`).
- **Problem:** Different AI tools and Git workflows install hooks in different ways, yet users need one consistent diagnosis when a hook is missing, disabled, untrusted, failing, or outdated.
- **Chosen design:** `classify_hook()` evaluates a provider-independent `HookSpec` in strict security-first order (`untrusted` -> `absent`/`disabled` -> `failed` -> `stale` -> `working`), checking `is_link_or_reparse()` on both `path` and `path.parent` and treating `expected_version` with `installed_version=None` as `stale` with neutral mismatch wording. `untrusted` and `failed` map to `broken`; `absent`, `disabled`, and `stale` map to `tidy`; `working` emits no finding. `[Intent]` `[Tested: test_all_six_hook_states_classified_and_grouped]` `[Tested: test_doctor_edge_cases_symlinks_truncation_sanitization_and_failures]`
- **Limits & failure modes:** Group/world-writable (`S_IWOTH | S_IWGRP`) and executable (`S_IXUSR`) permission bit checks apply only on POSIX (`os.name != "nt"`). `[OS behavior]`

### DOC-D4: Staged and tracked private-file leak detection with zero false positives on sanitized templates

- **Where:** `private_names.py` (`is_sanitized_template_path`, `is_private_file_path`), `private_files.py` (`check_staged_private_files`, `check_tracked_private_files`).
- **Problem:** Accidentally staging or committing `.env`, `*.local.*`, `id_rsa`, `*.key`, or `secrets.json` leaks credentials, whereas flagging `.env.example`, `secrets.example.json`, or `sk8r.toml` trains users to ignore warnings.
- **Chosen design:** `is_private_file_path()` checks `".sk8r-state"` anywhere in the path before `allow_shared_patterns` (matched segment-wise with `fnmatchcase`), exempts explicit template markers (`example`, `sample`, `template`, `dist`; `default`/`defaults` only on `.env.*`), and scopes `local`/`secret`/`secrets` name tokens to config/data extensions so source/docs files (`secrets.py`, `docs/secrets.md`, `local.py`, `foo.local.py`) never false-positive while `default.key` and `secrets.default.json` are flagged. `check_staged_private_files()` skips staged deletions (`D`) so `git rm --cached` clears `private.staged`, and `fix_hint` quotes paths with `shlex.quote()`. `private.staged` runs in both `quick` and full mode; `private.tracked` runs in full mode via `CoreGit.run("ls-files", "-z")`. `[Intent]` `[Tested: test_staged_and_tracked_private_files_detected_with_zero_false_positives_on_sanitized_configs]`
- **Limits & failure modes:** Filename-based matching does not inspect file contents for inline tokens inside generic source files.

### DOC-D6: Recognise sk8r's own private files, and look at unignored files and earlier commits

- **Where:** `private_names.py` (`is_private_file_path`, `PrivacyRules`, `privacy_rules`), `private_files.py` (`check_unignored_private_files`, `check_private_history`), `engine.py` (`Doctor.run`).
- **Problem:** Handoffs, a state folder with a custom name, `CLAUDE.local.md` and `.codex/auth.json` went unnoticed. So did private files a broad `git add` was about to pick up, and private files that were deleted but remain in earlier commits.
- **Chosen design:** State files are matched by folder and exact file shape (`undo/history.jsonl`, `backups/<record id>.bak`, `unfinished/`, `locks/write.lock`), so a custom folder is caught without `--state-dir` while `locks/poetry.lock` and `backups/db.bak` are not. Handoffs are matched by ID anywhere, and exempt when `[project] share_handoffs` is on. Letter case is ignored on every system, including for a custom state folder, because Windows and macOS usually treat both spellings as one file. `private.unignored` and `private.history` are `tidy` and list up to five paths in one finding. History comes from `CoreGit.history_paths()` in full mode only; a Git error or timeout becomes `private.history_unchecked` instead of stopping Doctor. `[Intent]` `[Tested: test_doctor_reports_missed_names_unignored_files_and_earlier_commits]` `[Tested: test_broad_add_commit_merge_and_export_leak_no_private_data]`
- **Ruled out:** Importing `HANDOFF_ID_RE` from `sk8r.handoff`, because core must not depend on it; a test keeps the two patterns in step. Reading history with `rev-list --objects`, which names a blob once and would miss a private file whose contents match another file.
- **Limits & failure modes:** Matching is by name, not contents. Stashes and unreachable commits aren't checked. A shallow clone only has the commits it fetched.

### DOC-D5: Isolated extension health checks via `CoreConnection`

- **Where:** `engine.py` (`Doctor.run`, `_finding_from_extension_result`).
- **Problem:** Extensions and trucks contribute domain checks through `CoreConnection.checks()`, and a buggy check must not crash the core report.
- **Chosen design:** In full mode, `Doctor.run()` surfaces `connection.failures()` as `extension.failure` (`broken`) findings and invokes each registered `CheckSpec.run(context)` inside `try / except Exception`, turning crashes and empty/missing `"status"` dicts into `broken` findings owned by the extension while remaining checks continue. A result may also carry `notes`: short lines about what the check can't see or doesn't cover. Doctor shows them even when nothing is broken, and they don't count as findings. `[Tested: test_setup_doctor_and_guide_say_what_the_class_leaves_out]` `[Intent]` `[Tested: test_undo_corruption_state_artifacts_and_extension_check_isolation]` `[Tested: test_doctor_edge_cases_symlinks_truncation_sanitization_and_failures]`

### DOC-D7: Name the setting, never its value

- **Where:** `checks.py` (`check_settings_file`, `_settings_summary`).
- **Problem:** `config.invalid` repeated the full error text, which can hold lead names, private paths and patterns. Workspace status shows the finding's text too.
- **Chosen design:** A finding lists the names of known settings that failed, or says to check file access, the UTF-8 and TOML syntax, or unknown settings. A local settings file is called `local sk8r.toml`, without its path. If `[agents]` or `[teammates]` exists, the policy is checked too, with the [repair text the guard uses](settings.md#set-d6-one-check-of-the-agent-policy-with-fixed-repair-text). `[Intent]` `[Tested: test_doctor_names_invalid_settings_without_values]`
- **Limits & failure modes:** An unknown or misspelled name isn't repeated, because it could be private. The person looks for it in the file. Without `[agents]` and `[teammates]`, this check stays quiet, because a project without a guard doesn't need them. Once a tool's guard is set up, `sk8r --ext TOOL doctor` reports a missing policy as broken.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `DoctorReport.format_lines` | Passes `path`, `summary`, `fix_hint`, and hook names/details through `sanitize_display_text()` | Prevents terminal escape sequences or bidi overrides from untrusted filenames or extension messages |
| Q2 | `check_records_readonly` | Reads `TODO.md` directly and calls `parse_pulse_block()` / `collect_pulse_warnings()` instead of `RecordsStore.read_pulse()` | `RecordsStore.read_pulse()` writes `pulse_notices.json` on warning transitions, which would violate Doctor's strict read-only contract |
| Q3 | `classify_hook` | Checks `trusted=False` and `is_link_or_reparse()` on both `path` and `path.parent` before checking `path.exists()` | Ensures an untrusted hook, dangling symlink, or symlinked parent folder is always flagged `untrusted` (`broken`), never downgraded to `absent` (`tidy`) |
| Q4 | `is_private_file_path` | Evaluates `.sk8r-state` anywhere in the path first, `allow_shared_patterns` (segment-aware `fnmatchcase`) second, and `is_sanitized_template_path()` before secret/local name matching | Keeps `.sk8r-state` always private (even nested `sub/.sk8r-state/` or under broad globs like `*.jsonl`) while exempting deliberately shared templates like `.env.example` and `secrets.sample.json` |
| Q5 | `Doctor.run` | Always runs `private.staged` and `private.unignored` in `quick=True` mode while deferring `private.tracked`, `private.history`, undo backup verification, and extension checks to full mode | Catching a secret about to be committed is fast and critical even during quick checks |
| Q6 | `privacy_rules` | Works out the state folder's path from the Git root, not the project root | Git reports paths from its root, so a state folder was missed when the project was a subfolder of the repository |
