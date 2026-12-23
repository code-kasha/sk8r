"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, Gemini Helium (Medium)
Date: 2026-12-24
Docs: src/sk8r/docs/code/core/setup.md
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sk8r.core.safewrite.snapshot import FileSnapshot, WriteReceipt

VALID_MODES = frozenset({"project", "local"})
VALID_GUARD_CHOICES = frozenset({"strict", "soft", "off"})


@dataclass(frozen=True)
class SetupContext:
    project_root: Path
    state_dir: Path
    mode: str = "project"
    guard_choice: str = "strict"
    tools: tuple[str, ...] = ()
    project_name: str | None = None
    project_kind: str | None = None


@dataclass(frozen=True)
class PlannedAction:
    step_id: str
    owner: str
    description: str
    kind: str
    relative_path: str | None = None
    local_state: bool = False
    external_path: Path | None = None
    content: bytes | None = None
    before_snapshot: FileSnapshot | None = None
    already_done: bool = False
    changes: tuple[str, ...] = ()


@dataclass(frozen=True)
class SetupStep:
    step_id: str
    owner: str
    title: str
    plan_fn: Callable[[SetupContext], list[PlannedAction] | tuple[PlannedAction, ...]]


@dataclass(frozen=True)
class SetupStepFailure:
    step_id: str
    owner: str
    reason: str


@dataclass(frozen=True)
class SharedFile:
    relative_path: str
    state: str
    content: bytes | None

    @property
    def text(self) -> str | None:
        if self.content is None:
            return None
        try:
            return self.content.decode("utf-8")
        except UnicodeDecodeError:
            return None


def _shared_file(action: PlannedAction, *, skipped: bool) -> SharedFile | None:
    if action.kind != "write_file" or action.local_state or action.relative_path is None:
        return None
    if skipped:
        return SharedFile(action.relative_path, "unchanged", action.content)
    existed = action.before_snapshot is not None and action.before_snapshot.exists
    return SharedFile(action.relative_path, "changed" if existed else "new", action.content)


@dataclass(frozen=True)
class SetupPlan:
    context: SetupContext
    actions: tuple[PlannedAction, ...]
    skipped: tuple[PlannedAction, ...]
    guard_choice: str
    external_paths: tuple[Path, ...]
    plan_digest: str
    failures: tuple[SetupStepFailure, ...] = ()
    allow_external_writes: bool = False

    @property
    def is_empty(self) -> bool:
        return len(self.actions) == 0

    def destination_for(self, action: PlannedAction) -> Path | None:
        if action.external_path is not None:
            return Path(action.external_path)
        if action.relative_path is None:
            return None
        base = self.context.state_dir if action.local_state else self.context.project_root
        return base.joinpath(*action.relative_path.split("/"))

    def shared_files(self) -> tuple[SharedFile, ...]:
        found = [_shared_file(action, skipped=False) for action in self.actions]
        found.extend(_shared_file(action, skipped=True) for action in self.skipped)
        return tuple(item for item in found if item is not None)

    def preview_lines(self) -> tuple[str, ...]:
        lines = [
            f"Project folder: {self.context.project_root}",
            f"State folder: {self.context.state_dir}",
            f"Setup mode: {self.context.mode}",
            f"Guard choice: {self.guard_choice}",
        ]
        if self.context.tools:
            lines.append("AI tools: " + ", ".join(self.context.tools))
        for action in self.actions:
            dest = self.destination_for(action)
            tag = (
                "external"
                if action.external_path is not None
                else ("local" if action.local_state else "project")
            )
            lines.append(f"[{tag}] {action.step_id}: {action.description} -> `{dest}`")
            lines.extend(f"  - {change}" for change in action.changes)
        for failed in self.failures:
            lines.append(f"[failed] {failed.owner} ({failed.step_id}): {failed.reason}")
        for skipped in self.skipped:
            lines.append(f"[already done] {skipped.step_id}: {skipped.description}")
        return tuple(lines)


@dataclass(frozen=True)
class SetupResult:
    applied: tuple[PlannedAction, ...]
    receipts: tuple[WriteReceipt, ...]
    skipped: tuple[PlannedAction, ...]
    cancelled: bool
    dry_run: bool
    message: str
