"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, DeepSeek V4.1 Flash (via OpenCode), Gemini Helium (High)
Date: 2026-12-27
Docs: src/sk8r/docs/code/core/undo.md
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sk8r.core.errors import ConfirmationRequiredError, UndoError, UnsafePathError
from sk8r.core.paths import resolve_state_dir
from sk8r.core.safewrite import SafeFileWriter, WriteReceipt
from sk8r.core.undo.apply import apply_single_record
from sk8r.core.undo.history import (
    append_history_files,
    append_history_jsonl,
    history_digest,
    load_active_history,
    preflight_history_writable,
)
from sk8r.core.undo.index import HistoryIdIndex
from sk8r.core.undo.models import (
    DamagedRecord,
    UndoOutcome,
    UndoPlan,
    UndoRecord,
    UndoResult,
)
from sk8r.core.undo.plan import build_undo_plan, latest_change
from sk8r.core.undo.recovery import (
    RecoveryMarker,
    build_post_commit_undo_error,
    clear_recovery_marker,
    load_recovery_markers,
)
from sk8r.core.undo.resolve import resolve_recovery_markers


class UndoStore:
    def __init__(
        self,
        project_root: Path,
        *,
        state_dir: Path | None = None,
        writer: SafeFileWriter | None = None,
        before_replace_hook: Callable[[Path], object] | None = None,
    ) -> None:
        self.project_root = Path(project_root).resolve(strict=False)
        self.state_dir = resolve_state_dir(self.project_root, state_dir=state_dir)
        self.undo_dir = self.state_dir / "undo"
        self.history_file = self.undo_dir / "history.jsonl"
        self.last_good_file = self.undo_dir / "history.last_good.jsonl"
        self.backups_dir = self.state_dir / "backups"
        self.unfinished_dir = self.state_dir / "unfinished"
        self.writer = writer or SafeFileWriter(self.project_root, state_dir=self.state_dir)
        self._before_replace_hook = before_replace_hook
        self._id_index = HistoryIdIndex()

    def set_before_replace_hook(self, hook: Callable[[Path], object] | None) -> None:
        self._before_replace_hook = hook

    def preflight_record(self) -> None:
        preflight_history_writable(self.undo_dir, self.history_file, self.last_good_file)

    def record_receipt(self, receipt: WriteReceipt, *, command: str = "sk8r") -> UndoRecord | None:
        if receipt.local_only or not receipt.committed:
            return None
        try:
            existing_ids = self._id_index.sync(self.history_file)
        except (UndoError, UnsafePathError) as exc:
            raise build_post_commit_undo_error(
                self.unfinished_dir, receipt, command=command, primary_recorded=False, exc=exc
            ) from exc
        if receipt.record_id in existing_ids:
            clear_recovery_marker(self.unfinished_dir, receipt.record_id)
            return None
        backup_name = receipt.backup_path.name if receipt.backup_path is not None else None
        record = UndoRecord(
            record_id=receipt.record_id, sequence_ns=time.time_ns(), relative_path=receipt.relative_path,
            kind=receipt.kind, before_sha256=receipt.before_snapshot.sha256,
            after_sha256=receipt.after_snapshot.sha256, backup_name=backup_name, command=command,
            committed=True, append_offset=receipt.append_offset,
            append_length=receipt.append_length, append_sha256=receipt.append_sha256,
        )
        entry: dict[str, Any] = {
            "type": "change", "record_id": record.record_id, "sequence_ns": record.sequence_ns,
            "relative_path": record.relative_path, "kind": record.kind,
            "before_sha256": record.before_sha256, "after_sha256": record.after_sha256,
            "backup_name": record.backup_name, "command": record.command, "committed": True,
        }
        if record.append_offset is not None:
            entry["append_offset"] = record.append_offset
        if record.append_length is not None:
            entry["append_length"] = record.append_length
        if record.append_sha256 is not None:
            entry["append_sha256"] = record.append_sha256

        primary_ok, redundancy_ok, exc = append_history_files(
            self.undo_dir, self.history_file, self.last_good_file, entry
        )
        if primary_ok:
            clear_recovery_marker(self.unfinished_dir, record.record_id)
        if primary_ok and redundancy_ok:
            return record
        raise build_post_commit_undo_error(
            self.unfinished_dir,
            receipt,
            command=command,
            primary_recorded=primary_ok,
            exc=exc,
        ) from exc

    def record_planned(self, *, record_id: str, relative_path: str, kind: str, command: str = "sk8r") -> None:
        append_history_jsonl(
            self.undo_dir, self.history_file, self.last_good_file,
            {
                "type": "change", "record_id": record_id, "sequence_ns": time.time_ns(),
                "relative_path": relative_path, "kind": kind, "before_sha256": None,
                "after_sha256": None, "backup_name": None, "command": command, "committed": False,
            },
        )

    def list_recovery_markers(self) -> tuple[tuple[RecoveryMarker, ...], tuple[Path, ...]]:
        try:
            recorded_ids = self._id_index.sync(self.history_file)
        except UndoError:
            recorded_ids = set()
        return load_recovery_markers(self.unfinished_dir, recorded_ids=recorded_ids)

    def resolve_recovery_markers(
        self,
        *,
        record_ids: tuple[str, ...] | None = None,
        resolve_all: bool = False,
        confirmed: bool = False,
        dry_run: bool = False,
        expect_digest: str | None = None,
    ) -> tuple[tuple[RecoveryMarker, ...], tuple[Path, ...], tuple[str, ...]]:
        def _run() -> tuple[tuple[RecoveryMarker, ...], tuple[Path, ...], tuple[str, ...]]:
            return resolve_recovery_markers(
                self.unfinished_dir,
                record_ids=record_ids,
                resolve_all=resolve_all,
                confirmed=confirmed,
                dry_run=dry_run,
                expect_digest=expect_digest,
                recorded_ids=self._id_index.sync(self.history_file),
            )

        if confirmed and not dry_run:
            with self.writer.lock("write"):
                return _run()
        return _run()

    def load_active_records(self) -> tuple[tuple[UndoRecord, ...], tuple[DamagedRecord, ...]]:
        active, damaged = load_active_history(self.history_file, self.last_good_file)
        markers, corrupt = self.list_recovery_markers()
        extra_damaged = [
            DamagedRecord(
                line_number=0,
                reason=f"unresolved unrecorded mutation ({m.record_id}, {m.kind}); resolve recovery first",
                raw_preview=m.record_id,
                relative_path=m.relative_path,
            )
            for m in markers
        ]
        extra_damaged.extend(
            DamagedRecord(
                line_number=0,
                reason=f"unreadable recovery marker `{path.name}`",
                raw_preview=path.name,
            )
            for path in corrupt
        )
        return active, (*damaged, *extra_damaged)

    def plan_undo(self, *, latest_only: bool = False) -> UndoPlan:
        digest = history_digest(self.history_file, self.last_good_file, unfinished_dir=self.unfinished_dir)
        active, damaged = self.load_active_records()
        plan = build_undo_plan(
            self.project_root,
            self.backups_dir,
            active,
            damaged,
            state_dir=self.state_dir,
            digest=digest,
        )
        return latest_change(plan) if latest_only else plan

    def _verify_plan_binding(self, plan: UndoPlan) -> None:
        if plan.project_root is not None and Path(plan.project_root).resolve(strict=False) != self.project_root:
            raise UndoError(
                f"sk8r: this undo plan belongs to `{plan.project_root}`, not `{self.project_root}`. Create a new undo plan.",
                message_id="core.20k",
            )
        if plan.state_dir is not None and Path(plan.state_dir).resolve(strict=False) != self.state_dir:
            raise UndoError(
                f"sk8r: this undo plan belongs to state folder `{plan.state_dir}`, not `{self.state_dir}`. Create a new undo plan.",
                message_id="core.20k",
            )

    def apply_undo(
        self,
        plan: UndoPlan | None = None,
        *,
        confirmed: bool = False,
        confirm_fn: Callable[[UndoPlan], bool] | None = None,
        dry_run: bool = False,
    ) -> UndoResult:
        current_plan = plan if plan is not None else self.plan_undo()
        self._verify_plan_binding(current_plan)
        if current_plan.is_empty:
            return UndoResult(outcomes=(), damaged=current_plan.damaged, cancelled=False, message="Nothing to undo.")
        if dry_run:
            return UndoResult(
                outcomes=tuple(
                    UndoOutcome(record=i.record, undone=False, reason=i.reason or "dry run", backup_path=i.backup_path)
                    for i in current_plan.items
                ),
                damaged=current_plan.damaged,
                cancelled=False,
                message="Dry run: nothing was written.",
            )
        if not confirmed:
            if confirm_fn is not None:
                if not confirm_fn(current_plan):
                    return UndoResult(outcomes=(), damaged=current_plan.damaged, cancelled=True, message="Nothing changed.")
            else:
                raise ConfirmationRequiredError(
                    "sk8r: nothing changed. Check the preview above, then confirm before applying.",
                    message_id="core.08b",
                )

        outcomes: list[UndoOutcome] = []
        blocked_paths = {d.relative_path for d in current_plan.damaged if d.relative_path}
        with self.writer.lock("write"):
            if (
                current_plan.history_digest
                and history_digest(
                    self.history_file, self.last_good_file, unfinished_dir=self.unfinished_dir
                )
                != current_plan.history_digest
            ):
                raise UndoError(
                    "sk8r: undo history changed after you reviewed the plan. Run undo again to review the updated list.",
                    message_id="core.20k",
                )
            if any(item.will_undo for item in current_plan.items):
                self.preflight_record()
            for item in current_plan.items:
                rec = item.record
                if not item.will_undo:
                    blocked_paths.add(rec.relative_path)
                    outcomes.append(
                        UndoOutcome(record=rec, undone=False, reason=item.reason, backup_path=item.backup_path)
                    )
                    continue
                outcome = apply_single_record(
                    self.project_root,
                    self.backups_dir,
                    rec,
                    blocked_paths,
                    before_replace_hook=self._before_replace_hook,
                )
                outcomes.append(outcome)
                if outcome.undone:
                    rev_ok, red_ok, rev_exc = append_history_files(
                        self.undo_dir, self.history_file, self.last_good_file,
                        {"type": "reversed", "reverses": rec.record_id, "reversed_at_ns": time.time_ns()},
                    )
                    if not rev_ok or not red_ok:
                        raise UndoError(
                            f"sk8r: `{rec.relative_path}` was restored on disk, but recording the undo reversal failed ({rev_exc}).",
                            message_id="core.20k",
                            details={
                                "committed": True, "operation": "undo_reversal",
                                "status": "incomplete_redundancy" if rev_ok else "unrecorded",
                                "record_id": rec.record_id, "relative_path": rec.relative_path,
                                "backup_path": str(outcome.backup_path) if outcome.backup_path else None,
                                "primary_recorded": rev_ok, "redundancy_recorded": red_ok,
                            },
                        ) from rev_exc
                else:
                    blocked_paths.add(rec.relative_path)

        undone = sum(1 for o in outcomes if o.undone)
        total = len(outcomes)
        left = total - undone
        msg = (
            f"Undid {'1 change' if total == 1 else f'all {total} changes'}."
            if left == 0
            else f"Undid {undone} of {total} changes; {left} left as they are."
        )
        return UndoResult(outcomes=tuple(outcomes), damaged=current_plan.damaged, cancelled=False, message=msg)
