# Session Handoffs & Pluggable Storage (`sk8r.handoff`)

For CLI examples, see the [handoff guide](../using/handoff.md).

## Summary

`sk8r.handoff` provides structured, reference-first session handoffs over a backend-neutral `HandoffStorage` `Protocol`, with `MarkdownHandoffStorage` as the zero-dependency default backend.

It separates metadata-only projections (`HandoffSummary`) from full handoff records (`Handoff`) so agents and workspace summaries can inspect open handoffs without hydrating full bodies, and keeps filesystem guarantees strictly inside the Markdown backend so future SQLite or `sk8-pg` backends can plug in cleanly.

**Layout:** Package (`handoff/`) split into backend-agnostic domain (`models.py`, `protocol.py`, `service.py`), storage adapters under `adapters/` (`adapters/markdown/codec.py`, `adapters/markdown/storage.py`), and curated re-exports (`__init__.py`).

## Minimal runnable example

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.handoff import HandoffService, MarkdownHandoffStorage

with TemporaryDirectory() as folder:
    root = Path(folder) / "demo"
    root.mkdir()
    service = HandoffService(MarkdownHandoffStorage(root, state_dir=Path(folder) / "state"))
    created = service.create(
        from_actor="gemini-4-neon",
        to_actor="claude-opus-5-5",
        summary="Finished Slice 2 storage seam",
        next_steps=("Review PR",),
    )
    assert service.count_open() == 1
    closed = service.close(created.handoff_id, status="done")
    assert closed.status == "done"
```

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `HANDOFF_STATUSES` | `models.py` | HANDOFF-D1 |
| `HANDOFF_NOTICE` | `models.py` | HANDOFF-D5 |
| `CLOSE_STATUSES` | `models.py` | HANDOFF-D1 |
| `HANDOFF_ID_RE` | `models.py` | HANDOFF-D1 |
| `HandoffSummary` | `models.py` | HANDOFF-D2 |
| `Handoff` | `models.py` | HANDOFF-D1, HANDOFF-D2 |
| `validate_handoff_id` | `models.py` | HANDOFF-D1 |
| `validate_handoff_status` | `models.py` | HANDOFF-D1 |
| `generate_handoff_id` | `models.py` | HANDOFF-D1 |
| `format_utc_timestamp` | `models.py` | HANDOFF-D1 |
| `handoff_to_summary` | `models.py` | HANDOFF-D2 |
| `validate_handoff` | `models.py` | HANDOFF-D1 |
| `HandoffStorage` | `protocol.py` | HANDOFF-D2 |
| `HandoffStorage.write` | `protocol.py` | HANDOFF-D2 |
| `HandoffStorage.read` | `protocol.py` | HANDOFF-D2 |
| `HandoffStorage.latest` | `protocol.py` | HANDOFF-D2 |
| `HandoffStorage.list_summaries` | `protocol.py` | HANDOFF-D2, Q1 |
| `HandoffStorage.count_open` | `protocol.py` | HANDOFF-D2, Q1 |
| `HandoffStorage.update_status` | `protocol.py` | HANDOFF-D1, HANDOFF-D2 |
| `register_storage_backend` | `protocol.py` | HANDOFF-D2 |
| `get_storage_backend` | `protocol.py` | HANDOFF-D2 |
| `list_storage_backends` | `protocol.py` | HANDOFF-D2 |
| `ShareableStorage` | `protocol.py` | HANDOFF-D4 |
| `ShareableStorage.set_share_handoffs` | `protocol.py` | HANDOFF-D4 |
| `render_handoff_markdown` | `adapters/markdown/codec.py` | HANDOFF-D3 |
| `parse_handoff_summary` | `adapters/markdown/codec.py` | HANDOFF-D2, HANDOFF-D3 |
| `parse_handoff_markdown` | `adapters/markdown/codec.py` | HANDOFF-D3 |
| `DEFAULT_HANDOFFS_REL` | `adapters/markdown/storage.py` | HANDOFF-D3 |
| `HANDOFFS_IGNORE_CONTENT` | `adapters/markdown/storage.py` | HANDOFF-D4 |
| `MarkdownHandoffStorage.set_share_handoffs` | `adapters/markdown/storage.py` | HANDOFF-D4 |
| `MarkdownHandoffStorage` | `adapters/markdown/storage.py` | HANDOFF-D3 |
| `MarkdownHandoffStorage.write` | `adapters/markdown/storage.py` | HANDOFF-D3 |
| `MarkdownHandoffStorage.read` | `adapters/markdown/storage.py` | HANDOFF-D3 |
| `MarkdownHandoffStorage.list_summaries` | `adapters/markdown/storage.py` | HANDOFF-D2, HANDOFF-D3, Q1 |
| `MarkdownHandoffStorage.latest` | `adapters/markdown/storage.py` | HANDOFF-D2, HANDOFF-D3 |
| `MarkdownHandoffStorage.count_open` | `adapters/markdown/storage.py` | HANDOFF-D2, HANDOFF-D3, Q1 |
| `MarkdownHandoffStorage.update_status` | `adapters/markdown/storage.py` | HANDOFF-D1, HANDOFF-D3 |
| `HandoffService` | `service.py` | HANDOFF-D1, HANDOFF-D2 |
| `HandoffService.create` | `service.py` | HANDOFF-D1 |
| `HandoffService.read` | `service.py` | HANDOFF-D2 |
| `HandoffService.latest` | `service.py` | HANDOFF-D2 |
| `HandoffService.list_summaries` | `service.py` | HANDOFF-D2 |
| `HandoffService.count_open` | `service.py` | HANDOFF-D2 |
| `HandoffService.close` | `service.py` | HANDOFF-D1 |
| `open_handoff_service` | `service.py` | HANDOFF-D2 |

## Conscious decisions

### HANDOFF-D1: Honest non-claiming lifecycle (`open`, `done`, `superseded`)

- **Where:** `models.py` (`HANDOFF_STATUSES`, `CLOSE_STATUSES`, `validate_handoff_status`), `service.py` (`HandoffService.create`, `HandoffService.close`).
- **Problem:** Advertising a `claimed` status on a local Markdown store would imply concurrency-safe atomic ownership without an atomic lease contract.
- **Chosen design:** Limit handoff statuses to `open`, `done`, and `superseded`, with deterministic UTC-prefixed IDs (`YYYYMMDDTHHMMSSZ-<hex>`). Atomic claim/lease semantics are deferred to future transactional backends (such as `sk8-pg`). `[Intent]` `[Tested: test_handoff_lifecycle_header_only_reads_and_storage_seam]`
- **Ruled out:** Adding an unbacked `claimed` status in Slice 2.
- **Limits:** `close` accepts `done` or `superseded`. The Markdown backend updates the status of an existing record without requiring that its previous status be `open`. The status is a record of progress, and ownership still needs coordination outside the handoff.

### HANDOFF-D2: Backend-independent `HandoffStorage` protocol with metadata-only projections

- **Where:** `protocol.py` (`HandoffStorage`, `register_storage_backend`, `get_storage_backend`), `models.py` (`HandoffSummary`, `Handoff`), `service.py` (`HandoffService`).
- **Problem:** Listing handoffs or counting open handoffs in workspace status should not require hydrating full record bodies, and future database backends should not inherit filesystem-specific assumptions.
- **Chosen design:** Define `HandoffStorage` around backend-independent guarantees (ID validation, immutable models, deterministic newest-first ordering, `HandoffError`/`HandoffNotFoundError`) with dedicated `list_summaries()` and `count_open()` methods returning `HandoffSummary` / `int`. Backends register via `register_storage_backend()`. `[Intent]` `[Tested: test_handoff_lifecycle_header_only_reads_and_storage_seam]`
- **Ruled out:** Coupling `HandoffService` directly to Markdown files or returning full `Handoff` objects from `list` queries.

### HANDOFF-D3: Markdown default backend with `SafeFileWriter` safety and header-only reads

- **Where:** `adapters/markdown/codec.py`, `adapters/markdown/storage.py` (`MarkdownHandoffStorage`, `DEFAULT_HANDOFFS_REL`).
- **Problem:** Default storage must be zero-dependency, human-readable, safe under `local_mode`, and resistant to symlinks, path traversal, and oversized files.
- **Chosen design:** Store one Markdown file per handoff under `.sk8r/handoffs/` (configurable via `[project] handoffs`, or inside `state_dir` when `local_mode=True`), performing all writes through `SafeFileWriter` (`local_state=self.local_mode`) and refusing symlinks/non-regular files. `list_summaries()` and `count_open()` read only the bounded `--- ... ---` header block without loading the body. `[Intent]` `[Tested: test_handoff_lifecycle_header_only_reads_and_storage_seam]` `[Tested: test_handoff_local_mode_isolation_and_symlink_rejection]`
- **Storage guarantees:** Listing and counting consider only Markdown filenames whose stem is a valid handoff ID. A matching file with unreadable or invalid UTF-8 data raises `HandoffError`. Notes may contain Markdown headings such as `## Next Steps` without changing the record’s next steps or references. `write()` requires the ID to be unused, and `update_status()` checks the original file snapshot before replacing it. These checks preserve existing data when writers collide. `[Tested: test_handoff_ignores_non_handoff_md_wraps_utf8_preserves_notes_and_checks_snapshot]`
- **Ruled out:** Shipping a SQLite backend before demonstrated need or storing all handoffs in a single mutable monolithic file.

### HANDOFF-D4: Handoffs are private unless the project shares them

- **Where:** `adapters/markdown/storage.py` (`HANDOFFS_IGNORE_CONTENT`, `MarkdownHandoffStorage.set_share_handoffs`), `protocol.py` (`ShareableStorage`), `service.py` (`open_handoff_service`).
- **Problem:** Handoffs often hold internal plans, and `git add -A` committed them.
- **Chosen design:** Under the same write lock as the handoff, and before it, the Markdown backend adds a `.gitignore` to the handoffs folder. It covers only itself, handoff IDs and sk8r's temporary files, because `[project] handoffs` can point at a folder with other files. `[project] share_handoffs = true` removes it at the next write or close, if its content is still exactly sk8r's. The setting reaches storage through the optional `ShareableStorage` protocol, so other backends keep working unchanged. `[Intent]` `[Tested: test_handoffs_stay_out_of_git_until_shared_and_user_files_are_untouched]` `[Tested: test_simultaneous_handoffs_and_backends_without_sharing_support]`
- **Ruled out:** Putting the setting in `[safety]`, where a project may only make things stricter. Passing a new keyword to storage factories, which would break existing ones.
- **Limits & failure modes:** An ignore file doesn't affect handoffs that Git already tracks; Doctor reports those. `open_handoff_service(handoffs_path=...)` doesn't read settings, so it stays private unless `share_handoffs=True` is passed too. Git ignore patterns can't limit the ID length, so a file whose name starts with a full handoff ID, such as `<handoff id>-notes.md`, is hidden too. A `!` rule to bring it back was ruled out, because it could also expose a file that a parent `.gitignore` hides.

### HANDOFF-D5: A handoff never grants permission

The Markdown reader checks Git before reading project handoffs. Ignore rules alone
cannot hide a file that a contributor has already committed. A path in the index
or current commit counts as Git-tracked, including staged additions and removals.
Only `share_handoffs = true` makes these records visible. Filtering happens before
reading headers, counting, applying limits, picking the latest record or opening
a specific ID for reading or closing. IDs with a UTC prefix later than the
current second stay hidden until that time. IDs with impossible dates or times
are excluded before loading the record.

Git's folder filter can miss a tracked path whose capitalization differs on disk.
The reader lists index and HEAD names without that filter, then compares case-folded
file names and normalized, case-folded parent paths. A case-only collision on a
case-sensitive volume is conservatively treated as tracked.

Tracking is checked once per folder scan and again on a direct read. A Git
inspection failure in a repository stops that operation. Local state and folders
outside Git require no Git lookup. The `git_tracked` flag is computed at read time
and is never taken from the file. It describes the path, not the author or the
history of copied files. Concurrent changes to the Git index and files are not
one atomic snapshot.

Treat sender names, next steps and notes as unverified context. Check the current
user request and project agreement before acting. The CLI, context and MCP show
this boundary even for untracked records. Session summaries expose counts only.

[Tested: test_git_handoffs_need_opt_in_across_project_and_workspace]
[Tested: test_git_tracking_survives_case_differences_in_the_index]
[Tested: test_invalid_date_and_self_reported_tracking_are_ignored]
[Tested: test_tracked_handoff_visibility_and_trust_in_mcp]

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `MarkdownHandoffStorage.list_summaries` | Reads only up to the closing `---` header delimiter (bounded at 8 KiB) | Supports minimum-sufficient-context listing and open-count checks even if a handoff body is large |
| Q2 | `MarkdownHandoffStorage.latest` | Finds a matching header first, then reads one complete record | Use `list_summaries` when the summary is enough. Use `latest` or `read` when you need the next steps and references. |
