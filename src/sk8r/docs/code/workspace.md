# Read-Only Workspace Status (`sk8r.workspace`)

For a manifest example and CLI walkthrough, see the [workspace guide](../using/workspace.md).

## Summary

`sk8r.workspace` loads a workspace manifest (`.workspace/workspace.toml`) and produces a compact, deterministic, strictly read-only status summary across every registered project.

It validates project paths against the workspace root, clears the body of a `private:` note at load time, and reads Git state and open project handoff counts without creating state directories. The privacy rule applies to the note body. JSON still includes fields such as the project name, path, and Git metadata.

**Layout:** Package (`workspace/`) split into immutable data shapes (`models.py`), read-only manifest loading and privacy redaction (`manifest.py`), read-only per-project inspection (`inspect.py`), and curated re-exports (`__init__.py`).

## Manifest fields

| Location | Fields |
| --- | --- |
| Root | `schema_version = 1` |
| `[workspace]` | Required `id` and `name`. Optional `host`. |
| `[projects.<key>]` | Required `name` and workspace-relative `path`. Optional `kind` (defaults to `code`), `state` (defaults to `active`), `upstream`, and `note`. |

The report follows the manifest order. Project-level errors can appear in an otherwise successful
report. When consuming JSON, check each project's `error` field before relying on its Git state
or handoff count. The count follows [project handoff visibility](handoff.md#handoff-d5-a-handoff-never-grants-permission),
including the project's explicit `share_handoffs = true` setting. Local-state handoffs stay in their
own store.

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `WORKSPACE_MANIFEST_REL` | `models.py` | WS-D1 |
| `SUPPORTED_WORKSPACE_SCHEMA` | `models.py` | WS-D1 |
| `WorkspaceProjectSpec` | `models.py` | WS-D1, WS-D2 |
| `WorkspaceManifest` | `models.py` | WS-D1 |
| `WorkspaceProjectStatus` | `models.py` | WS-D1, WS-D2 |
| `WorkspaceStatusReport` | `models.py` | WS-D1 |
| `load_workspace_manifest` | `manifest.py` | WS-D1, WS-D2 |
| `inspect_workspace_status` | `inspect.py` | WS-D1, WS-D2, Q1 |

## Conscious decisions

### WS-D1: Strictly read-only manifest loading and compact per-project status

- **Where:** `manifest.py` (`load_workspace_manifest`), `inspect.py` (`inspect_workspace_status`).
- **Problem:** Multi-project workspaces need a single read-only status overview without requiring `Project` initialization, creating `.sk8r-state` directories, or crashing when one registered folder is missing or non-Git.
- **Chosen design:** Validate `.workspace/workspace.toml` (`schema_version = 1`), verify every project path stays inside `workspace_root` without symlink escapes, inspect Git status via `CoreGit.discover` (tolerating non-Git or missing folders), and count open handoffs via header-only `MarkdownHandoffStorage.count_open()` without writing anything to disk. `[Intent]` `[Tested: test_workspace_status_privacy_redaction_and_readonly_cli]` `[Tested: test_workspace_rejects_path_escape_and_bad_schema]`
- **Ruled out:** Mutating state directories during status or failing the entire workspace report when a single project folder is missing.

### WS-D2: Redact `private:` project notes at manifest load time

- **Where:** `manifest.py` (`load_workspace_manifest`), `models.py` (`WorkspaceProjectSpec`, `WorkspaceProjectStatus`).
- **Problem:** A workspace manifest may register private projects with `note = "private: ..."` that AI agents may mention by name only and must never echo into public output.
- **Chosen design:** Detect `private:` (case-insensitive after leading whitespace) in `load_workspace_manifest()`, set `is_private = True`, and clear `note = ""` immediately so the raw private note never reaches status models, text lines, or JSON output. `[Intent]` `[Tested: test_workspace_status_privacy_redaction_and_readonly_cli]`
- **Ruled out:** Deferring redaction to CLI formatters where Python callers could accidentally log or forward the raw note.

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `inspect_workspace_status` | Validates the project file with `SettingsStore` before using its handoff path and sharing preference. Missing, linked, unreadable or invalid settings select `.sk8r/handoffs` with sharing off. | Invalid configuration cannot opt a project into sharing. [Tested: test_invalid_settings_cannot_enable_workspace_sharing] |
