# Core Records (`sk8r.core.records`)

## Summary

Maintains `TODO.md` (with its top `## Pulse` section and non-blocking consistency checks) and append-only `log.md` with bounded tail reads and terminal sanitization.

**Layout:** Package (`records/`) divided **by action** — pure data/sanitization (`models.py`), pure Markdown formatting (`pulse_format.py`), one file per action (`read_pulse.py`, `update_pulse.py`, `append_log.py`, `read_log.py`), and a thin `RecordsStore` facade (`store.py`).

## Minimal runnable example

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from sk8r.core.records import RecordsStore

with TemporaryDirectory() as folder:
    root = Path(folder) / "day-trip"
    root.mkdir()
    state = Path(folder) / "state"
    records = RecordsStore(root, state_dir=state)
    next_step = "T2: Check Sunday train times. Don't book anything."
    records.update_pulse(
        in_progress=["T1: Plan the Sunday museum visit"],
        next_step=next_step,
    )
    entry, receipt = records.append_log(
        "Moved to Sunday because the museum is closed on Saturday.",
        actor="planner",
    )
    assert receipt.committed

    reader = RecordsStore(root, state_dir=state)
    pulse = reader.read_pulse(chat_id="trip-review", new_chat=True)
    (latest,) = reader.read_log_tail(limit=1)
    assert pulse.next_step == next_step
    assert latest.record_id == entry.record_id
    print(latest.message)
    print(pulse.format_line())
```

## Symbol map

| Symbol | File | Decision / Quirk |
| --- | --- | --- |
| `sanitize_display_text` | `models.py` | REC-D1, Q1 |
| `PulseWarning` | `models.py` | REC-D1, REC-D2 |
| `PulseState` | `models.py` | REC-D1, REC-D2 |
| `PulseState.format_line` | `models.py` | REC-D1, Q1 |
| `LogEntry` | `models.py` | REC-D1, REC-D3 |
| `is_utf8_text` | `pulse_format.py` | REC-D1, REC-D2 |
| `parse_pulse_block` | `pulse_format.py` | REC-D1, Q2, Q6 |
| `extract_preserved_pulse_lines` | `pulse_format.py` | REC-D1, Q2 |
| `render_pulse_section` | `pulse_format.py` | REC-D1, REC-D2 |
| `parse_task_statuses` | `pulse_format.py` | REC-D1, REC-D2 |
| `collect_pulse_warnings` | `pulse_format.py` | REC-D1, REC-D2, Q3 |
| `read_pulse_action` | `read_pulse.py` | REC-D2, Q2, Q4 |
| `update_pulse_action` | `update_pulse.py` | REC-D2, Q2 |
| `append_log_action` | `append_log.py` | REC-D3, Q5 |
| `read_log_tail_bounded` | `read_log.py` | REC-D3, Q5 |
| `read_log_tail_action` | `read_log.py` | REC-D3, Q5 |
| `RecordsStore` | `store.py` | REC-D1, REC-D2, REC-D3 |
| `RecordsStore.read_pulse` | `store.py` | REC-D2, Q2, Q4 |
| `RecordsStore.update_pulse` | `store.py` | REC-D2, Q2 |
| `RecordsStore.append_log` | `store.py` | REC-D3, Q5 |
| `RecordsStore.read_log_tail` | `store.py` | REC-D3, Q5 |

## Conscious decisions

### REC-D1: Pure Pulse parsing and display sanitization separated from file I/O

- **Where:** `models.py`, `pulse_format.py`.
- **Problem:** Plan and log files are hand-editable Markdown that may come from untrusted repositories or carry terminal escape codes and bidi override characters.
- **Chosen design:** Keep `models.py` and `pulse_format.py` 100% pure with no disk access. `sanitize_display_text()` strips 7-bit and 8-bit C1 ANSI CSI/OSC/DCS/SOS/PM/APC escapes (including colon CSI parameters `0x30..0x3F` and `\x9c` ST), Unicode bidi/zero-width characters (`U+061C`, `U+200B..U+200F`, `U+202A..U+202E`, `U+2060..U+2069`, `U+FEFF`), and C0/C1/DEL control characters, converting `\t`, `\r\n`, `\r`, `\n`, and Unicode line/paragraph separators (`U+2028`, `U+2029`) to `" "`. `[Intent]` `[Tested: test_hand_edited_pulse_warns_once_sanitizes_and_never_blocks_commits]`
- **Limits & failure modes:** Fenced code blocks (` ``` ` / `~~~`) are skipped when locating `## Pulse` and task checkboxes; `update_pulse_action()` preserves UTF-8 BOM, CRLF/LF endings, and non-bullet comment/note lines inside the Pulse block (custom `- ` bullet lines inside `## Pulse` are still treated as Pulse items rather than preserved prose). `[Tested: test_records_fenced_pulse_bom_crlf_comments_and_notice_isolation]`

### REC-D2: Bounded Pulse reads, non-blocking consistency warnings, and per-chat notice deduplication

- **Where:** `read_pulse.py`, `update_pulse.py`, `store.py`.
- **Problem:** Hand-edited `TODO.md` files can drift from `## Pulse`. Blocking commits on drift obstructs work, repeating identical warnings creates noise, and reading unbounded files risks high memory use.
- **Chosen design:** `read_pulse_action()` caps reads at `max_pulse_bytes` (`16384`) and `max_plan_bytes` (`262144`), always sets `can_commit=True`, and deduplicates identical warning signatures per `chat_id` in `state_dir/pulse_notices.json` until `new_chat=True` or warnings change. `update_pulse_action()` validates single-line items, snapshots `plan_file`, splices only `## Pulse`, and writes via `SafeFileWriter`. `[Intent]` `[Tested: test_hand_edited_pulse_warns_once_sanitizes_and_never_blocks_commits]` `[Tested: test_all_seven_core_parts_work_together_in_isolated_worktree]`
- **Limits & failure modes:** A `## Pulse` starting past `16384` bytes reads as `missing_pulse`; a plan that isn't UTF-8 gives `unreadable_plan` instead, also when the Pulse itself can be read `[Tested: test_unreadable_plan_is_not_called_a_missing_pulse]` `[Tested: test_pulse_with_unreadable_text_below_it_is_reported]`; `read_pulse()` writes `pulse_notices.json` on warning transitions. `[Untested]`

### REC-D3: Append-only canonical logs and reverse-seek bounded tail reads

- **Where:** `append_log.py`, `read_log.py`, `store.py`.
- **Problem:** Rewriting `log.md` on every append causes O(N^2) backup growth; reading from byte 0 wastes memory; user message overrides would make shared logs inconsistent.
- **Chosen design:** `append_log_action()` formats `message_id` through `catalogue.render_for_log()`, joins the lines of a message with a space, sanitizes actor and message `[Tested: test_log_entry_with_several_lines_keeps_the_words_apart]`, and appends via `SafeFileWriter.append_bytes()`. `read_log_tail_bounded()` reverse-seeks up to `max_bytes`, counts non-blank lines rather than raw newlines so blank-line-separated logs never stop early, drops a leading mid-line fragment when `position > 0`, and returns `(entries, has_more)`; `read_log_tail_action()` returns the entries tuple. `[Intent]` `[Tested: test_log_tail_is_bounded_and_append_scales_linearly]`
- **Limits & failure modes:** A single line longer than `max_bytes` is dropped when `position > 0`; hand-edited lines without three `|` separators degrade to message-only `LogEntry`. `[Untested]`

## Subtle invariants & quirks

| ID | Symbol | Quirk | Why |
| --- | --- | --- | --- |
| Q1 | `sanitize_display_text` | Strips 7-bit/C1 CSI/OSC/DCS/SOS/PM/APC (full `0x30..0x3F` CSI params), bidi/zero-width (including `U+061C`), and control chars (turning tabs and line breaks into spaces); `PulseState.format_line()` calls it defensively | Prevents terminal injection, C1 hidden payloads, line-break spoofing, and Trojan-Source bidi spoofing from hand-edited plans |
| Q2 | `parse_pulse_block` | Ends `## Pulse` at the next visible `#` or `##` heading and skips HTML comments, including comments spanning several lines, and empty placeholders | Commented-out headings and bullets stay out of Pulse discovery |
| Q3 | `collect_pulse_warnings` | Matches task IDs containing at least one digit against `parse_task_statuses()`, stopping at the first finished task per field | A reference like `T2` can trigger a warning. A word like `Add` in a plain-English checkbox cannot serve as a task ID. |
| Q4 | `read_pulse_action` | Writes `state_dir/pulse_notices.json` through `SafeFileWriter(..., local_state=True)` and clears `chat_id` when warnings clear | Remembers seen warning signatures across restarts without touching project files |
| Q5 | `read_log_tail_action` | Drops the first line whenever `position > 0` after reverse-seeking `max_bytes`, and splits with `split("|", 3)` | Avoids returning a truncated mid-line slice and keeps `|` characters inside `message` intact |
| Q6 | `parse_pulse_block` | Reads `Next` and `In progress` labels in plain or bold text, and a bold label alone on its line without a colon. `update_pulse_action` replaces them with the plain layout. | People write these labels in bold too, as `**In progress**` and `**Next:**`. Before, such plans showed no next step. [Tested: test_bold_labels_and_the_older_pulse_layout_are_read_and_replaced] |
