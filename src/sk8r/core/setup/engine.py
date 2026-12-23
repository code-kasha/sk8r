"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/setup.md
"""

from __future__ import annotations

import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sk8r.core.errors import ConfirmationRequiredError, SetupError
from sk8r.core.paths import resolve_project_path, resolve_state_dir
from sk8r.core.safewrite import SafeFileWriter
from sk8r.core.safewrite.snapshot import FileSnapshot, WriteReceipt, new_record_id
from sk8r.core.settings import SettingsStore
from sk8r.core.setup.core import plan_core_setup_actions
from sk8r.core.setup.models import (
    VALID_GUARD_CHOICES,
    VALID_MODES,
    PlannedAction,
    SetupContext,
    SetupPlan,
    SetupResult,
    SetupStep,
    SetupStepFailure,
)
from sk8r.core.setup.validate import (
    classify_action,
    compute_plan_digest,
    validated_external_paths,
    verify_no_drift,
    verify_plan_binding,
)
from sk8r.core.undo import UndoStore


class SetupEngine:
    def __init__(
        self,
        project_root: Path,
        *,
        state_dir: Path | None = None,
        writer: SafeFileWriter | None = None,
        undo: UndoStore | None = None,
        settings: SettingsStore | None = None,
        user_defaults_path: Path | None = None,
        user_data: dict[str, Any] | None = None,
        on_step_failure: Callable[[str, str, str], object] | None = None,
    ) -> None:
        self.project_root = Path(project_root).resolve(strict=False)
        self._explicit_state_dir = Path(state_dir).resolve(strict=False) if state_dir is not None else None
        self.state_dir = resolve_state_dir(self.project_root, state_dir=self._explicit_state_dir)
        if writer is not None and (
            writer.project_root != self.project_root or writer.state_dir != self.state_dir
        ):
            raise SetupError(
                f"sk8r: injected writer belongs to `{writer.project_root}` (state `{writer.state_dir}`), not `{self.project_root}` (state `{self.state_dir}`)."
            )
        self.writer = writer or SafeFileWriter(self.project_root, state_dir=self.state_dir)
        self.undo = undo or UndoStore(self.project_root, state_dir=self.state_dir, writer=self.writer)
        self.settings = settings or SettingsStore()
        self._default_user_defaults_path = user_defaults_path
        self._default_user_data = user_data
        self._on_step_failure = on_step_failure
        self._steps: list[SetupStep] = [
            SetupStep(
                step_id="core.setup",
                owner="core",
                title="Core project setup",
                plan_fn=lambda ctx: plan_core_setup_actions(self.settings, ctx),
            )
        ]

    def set_settings_store(self, settings: SettingsStore) -> None:
        self.settings = settings

    def set_step_failure_callback(self, callback: Callable[[str, str, str], object] | None) -> None:
        self._on_step_failure = callback

    def register_step(self, step: SetupStep) -> None:
        if any(existing.step_id == step.step_id for existing in self._steps):
            raise SetupError(f"Setup step `{step.step_id}` is already registered.")
        self._steps.append(step)

    def steps(self) -> tuple[SetupStep, ...]:
        return tuple(self._steps)

    def _external_writes_permitted(
        self,
        ctx: SetupContext,
        actions: list[PlannedAction],
        *,
        user_defaults_path: Path | None,
        user_data: dict[str, Any] | None,
    ) -> bool:
        config_base = ctx.state_dir if ctx.mode == "local" else ctx.project_root
        config_path = config_base / "sk8r.toml"
        project_data: dict[str, Any] | None = None
        for action in actions:
            if action.step_id == "core.config" and action.content is not None:
                try:
                    parsed = tomllib.loads(action.content.decode("utf-8"))
                    if isinstance(parsed, dict):
                        project_data = parsed
                except (UnicodeDecodeError, tomllib.TOMLDecodeError):
                    project_data = None
                break
        loaded = self.settings.load(
            user_defaults_path=user_defaults_path,
            user_data=user_data,
            project_config_path=config_path if project_data is None and config_path.exists() else None,
            project_data=project_data,
        )
        return bool(loaded.get("safety", "allow_external_writes"))

    def plan_setup(
        self,
        *,
        mode: str = "project",
        guard_choice: str = "strict",
        tools: tuple[str, ...] | list[str] = (),
        project_name: str | None = None,
        project_kind: str | None = None,
        user_defaults_path: Path | None = None,
        user_data: dict[str, Any] | None = None,
    ) -> SetupPlan:
        if mode not in VALID_MODES:
            raise SetupError(f"Setup mode `{mode}` should be `project` or `local`.")
        if guard_choice not in VALID_GUARD_CHOICES:
            raise SetupError(f"Guard choice `{guard_choice}` should be `strict`, `soft`, or `off`.")

        effective_state = resolve_state_dir(
            self.project_root, state_dir=self._explicit_state_dir, local_mode=(mode == "local")
        )
        eff_user_path = user_defaults_path if user_defaults_path is not None else self._default_user_defaults_path
        eff_user_data = user_data if user_data is not None else self._default_user_data
        ctx = SetupContext(
            self.project_root, effective_state, mode, guard_choice, tuple(tools), project_name, project_kind
        )

        pending: list[PlannedAction] = []
        skipped: list[PlannedAction] = []
        external_paths: list[Path] = []
        step_failures: list[SetupStepFailure] = []

        for step in self._steps:
            if step.step_id == "core.setup" and step.owner == "core":
                raw_actions = plan_core_setup_actions(
                    self.settings, ctx, user_defaults_path=eff_user_path, user_data=eff_user_data
                )
            elif step.owner == "core":
                raw_actions = step.plan_fn(ctx)
            else:
                try:
                    raw_actions = step.plan_fn(ctx)
                except Exception as exc:
                    reason = str(exc) or type(exc).__name__
                    step_failures.append(SetupStepFailure(step_id=step.step_id, owner=step.owner, reason=reason))
                    if self._on_step_failure is not None:
                        self._on_step_failure(step.owner, f"setup:{step.step_id}", reason)
                    continue

            for action in raw_actions:
                classified, is_skipped = classify_action(ctx, action)
                if is_skipped:
                    skipped.append(classified)
                else:
                    pending.append(classified)
                    if classified.kind == "external_write" and classified.external_path is not None:
                        external_paths.append(Path(classified.external_path))

        allow_ext_setting = self._external_writes_permitted(
            ctx,
            pending,
            user_defaults_path=eff_user_path,
            user_data=eff_user_data,
        )
        return SetupPlan(
            ctx,
            tuple(pending),
            tuple(skipped),
            guard_choice,
            tuple(external_paths),
            compute_plan_digest(ctx, pending, allow_external_writes=allow_ext_setting),
            tuple(step_failures),
            allow_external_writes=allow_ext_setting,
        )

    def apply_setup(
        self,
        plan: SetupPlan,
        *,
        confirmed: bool = False,
        confirm_fn: Callable[[SetupPlan], bool] | None = None,
        dry_run: bool = False,
        allow_external: bool = False,
    ) -> SetupResult:
        verify_plan_binding(self.project_root, self._explicit_state_dir, plan)
        plan_state = Path(plan.context.state_dir).resolve(strict=False)
        if self.writer.state_dir != plan_state:
            raise SetupError(
                f"sk8r: setup writer state folder `{self.writer.state_dir}` does not match plan state folder `{plan_state}`.",
                message_id="core.22a",
            )
        if plan.is_empty:
            return SetupResult((), (), plan.skipped, False, dry_run, "Everything is already set up.")
        if dry_run:
            return SetupResult((), (), plan.skipped, False, True, "Dry run: nothing was written.")
        external_targets = validated_external_paths(plan)
        if external_targets:
            places = ", ".join(f"`{p}`" for p in external_targets)
            if not plan.allow_external_writes:
                raise SetupError(
                    f"sk8r: writing outside the project at {places} is disabled by `safety.allow_external_writes`.",
                    message_id="core.08b",
                )
            if not allow_external:
                raise SetupError(
                    f"sk8r: setup needs your explicit yes to write outside the project at {places}.",
                    message_id="core.08b",
                )
        if not confirmed:
            if confirm_fn is not None:
                if not confirm_fn(plan):
                    return SetupResult((), (), plan.skipped, True, False, "Nothing changed.")
            else:
                raise ConfirmationRequiredError(
                    "sk8r: nothing changed. Check the preview above, then confirm before applying.",
                    message_id="core.08b",
                )

        applied: list[PlannedAction] = []
        receipts: list[WriteReceipt] = []
        with self.writer.lock("write"):
            verify_no_drift(plan)
            for action in plan.actions:
                receipts.append(self._apply_action(plan, action))
                applied.append(action)

        return SetupResult(
            tuple(applied), tuple(receipts), plan.skipped, False, False, f"Applied {len(applied)} setup steps."
        )

    def _apply_action(self, plan: SetupPlan, action: PlannedAction) -> WriteReceipt:
        if action.kind == "ensure_dir":
            assert action.relative_path is not None
            receipt = self.writer.ensure_dir(
                action.relative_path, local_state=action.local_state, lock_held=True
            )
            if receipt is None:
                base = plan.context.state_dir if action.local_state else plan.context.project_root
                target = resolve_project_path(
                    base, action.relative_path, allow_git_dir=action.local_state, check_target_symlink=True
                )
                receipt = WriteReceipt(
                    record_id=new_record_id("setup-dir"),
                    relative_path=action.relative_path,
                    target_path=target,
                    kind="dir_created",
                    before_snapshot=FileSnapshot(exists=False),
                    after_snapshot=FileSnapshot(exists=True),
                    backup_path=None,
                    committed=True,
                    local_only=action.local_state,
                )
        elif action.kind == "write_file":
            assert action.relative_path is not None and action.content is not None
            receipt = self.writer.write_bytes(
                action.relative_path, action.content,
                expected_snapshot=action.before_snapshot, local_state=action.local_state, lock_held=True,
            )
        else:
            assert action.external_path is not None and action.content is not None
            ext_target = Path(action.external_path).resolve(strict=False)
            return SafeFileWriter(ext_target.parent, state_dir=plan.context.state_dir).write_bytes(
                ext_target.name, action.content,
                expected_snapshot=action.before_snapshot, local_state=False, lock_held=True,
            )

        if not action.local_state and not self.writer.has_commit_callback:
            self.undo.record_receipt(receipt, command=f"setup:{action.step_id}")
        return receipt
