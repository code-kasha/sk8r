"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/connection.md
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sk8r.core.connection.models import (
    VALID_MOMENTS,
    CheckSpec,
    CommandSpec,
    Extension,
    ExtensionFailure,
    GuideTopic,
    MomentDecision,
    MomentSpec,
)
from sk8r.core.connection.validate import validate_extension
from sk8r.core.errors import Sk8rError
from sk8r.core.messages import MessageCatalogue
from sk8r.core.settings import SettingSpec, SettingsStore
from sk8r.core.setup import SetupEngine, SetupStep


class CoreConnection:
    def __init__(
        self,
        *,
        catalogue: MessageCatalogue | None = None,
        settings: SettingsStore | None = None,
        setup_engine: SetupEngine | None = None,
    ) -> None:
        self.catalogue = catalogue or MessageCatalogue()
        self.settings = settings or SettingsStore(catalogue=self.catalogue)
        self.setup_engine = setup_engine
        if self.setup_engine is not None:
            self.setup_engine.set_settings_store(self.settings)
            self.setup_engine.set_step_failure_callback(self._record_failure)
        self._extensions: dict[str, Extension] = {}
        self._commands: dict[str, CommandSpec] = {}
        self._checks: dict[str, CheckSpec] = {}
        self._setup_steps: dict[str, SetupStep] = {}
        self._moments: dict[str, list[MomentSpec]] = {m: [] for m in VALID_MOMENTS}
        self._guide_topics: dict[str, GuideTopic] = {}
        self._failures: list[ExtensionFailure] = []

    def _record_failure(self, name: str, stage: str, reason: str) -> None:
        self._failures.append(ExtensionFailure(name=name, stage=stage, reason=reason))

    def register(self, ext: Extension) -> bool:
        ext_name = getattr(ext, "name", "<unknown>") or "<unknown>"
        try:
            existing_steps = set(self._setup_steps) | (
                {s.step_id for s in self.setup_engine.steps()} if self.setup_engine else set()
            )
            checked = validate_extension(
                ext,
                existing_extensions=set(self._extensions),
                existing_commands=set(self._commands),
                existing_settings={s.full_key for s in self.settings.specs()},
                existing_checks=set(self._checks),
                existing_steps=existing_steps,
                existing_guides=set(self._guide_topics),
                catalogue=self.catalogue,
            )
            if checked.messages:
                self.catalogue.register(checked.messages, owner=checked.name)
            for spec in checked.settings:
                self.settings.register(
                    SettingSpec(
                        spec.section,
                        spec.key,
                        spec.kind,
                        spec.default,
                        spec.description,
                        checked.name,
                        spec.choices,
                        spec.allow_empty,
                        spec.single_line,
                        spec.min_value,
                        spec.max_value,
                        spec.safety_rank,
                        spec.validator,
                    )
                )
            for cmd in checked.commands:
                self._commands[cmd.name] = CommandSpec(cmd.name, cmd.summary, cmd.handler, checked.name, cmd.options)
            for chk in checked.checks:
                self._checks[chk.code] = CheckSpec(chk.code, chk.title, chk.run, checked.name)
            for step in checked.setup_steps:
                owned = SetupStep(step.step_id, checked.name, step.title, step.plan_fn)
                self._setup_steps[owned.step_id] = owned
                if self.setup_engine is not None:
                    self.setup_engine.register_step(owned)
            for mom in checked.moments:
                self._moments[mom.moment].append(MomentSpec(mom.moment, mom.handler, checked.name))
            if checked.guide_topic is not None:
                t = checked.guide_topic
                self._guide_topics[t.slug] = GuideTopic(t.slug, t.title, t.summary, t.content, checked.name)
            self._extensions[checked.name] = checked
            return True
        except Exception as exc:
            self._record_failure(str(ext_name), "register", str(exc))
            return False

    def load_factory(self, name: str, factory: Callable[[], Extension]) -> bool:
        try:
            ext = factory()
        except Exception as exc:
            self._record_failure(name, "load", str(exc))
            return False
        return self.register(ext)

    def dispatch_moment(self, moment: str, payload: dict[str, Any] | None = None) -> list[tuple[str, Any]]:
        if moment not in VALID_MOMENTS:
            raise Sk8rError(f"Unknown moment `{moment}`.")
        data = dict(payload or {})
        results: list[tuple[str, Any]] = []
        for spec in self._moments[moment]:
            try:
                results.append((spec.owner, spec.handler(dict(data))))
            except Exception as exc:
                self._record_failure(spec.owner, f"moment:{moment}", str(exc))
        return results

    def dispatch_before_action(self, payload: dict[str, Any] | None = None) -> MomentDecision:
        data = dict(payload or {})
        results: list[tuple[str, Any]] = []
        for spec in self._moments["before_action"]:
            try:
                outcome = spec.handler(dict(data))
            except Exception as exc:
                reason = str(exc) or type(exc).__name__
                self._record_failure(spec.owner, "moment:before_action", reason)
                return MomentDecision(
                    allowed=False,
                    owner=spec.owner,
                    reason=reason,
                    results=tuple(results),
                )
            if isinstance(outcome, MomentDecision):
                if not outcome.allowed:
                    return MomentDecision(
                        allowed=False,
                        owner=outcome.owner or spec.owner,
                        reason=outcome.reason or "blocked by extension",
                        results=tuple(results),
                    )
                results.append((spec.owner, outcome))
                continue
            if outcome is False:
                return MomentDecision(
                    allowed=False,
                    owner=spec.owner,
                    reason="blocked by extension",
                    results=tuple(results),
                )
            if isinstance(outcome, dict) and (
                outcome.get("allowed") is False or outcome.get("allow") is False
            ):
                reason = str(outcome.get("reason") or "blocked by extension")
                return MomentDecision(
                    allowed=False,
                    owner=spec.owner,
                    reason=reason,
                    results=tuple(results),
                )
            results.append((spec.owner, outcome))
        return MomentDecision(allowed=True, results=tuple(results))

    def run_command(self, name: str, args: tuple[str, ...] | list[str] = ()) -> Any:
        spec = self._commands.get(name)
        if spec is None:
            raise Sk8rError(f"sk8r: there's no command `{name}`.", message_id="core.15d")
        return spec.handler(tuple(args))

    def extensions(self) -> tuple[str, ...]:
        return tuple(sorted(self._extensions))

    def commands(self) -> tuple[CommandSpec, ...]:
        return tuple(self._commands[k] for k in sorted(self._commands))

    def checks(self) -> tuple[CheckSpec, ...]:
        return tuple(self._checks[k] for k in sorted(self._checks))

    def setup_steps(self) -> tuple[SetupStep, ...]:
        return tuple(self._setup_steps[k] for k in sorted(self._setup_steps))

    def guide_topics(self) -> tuple[GuideTopic, ...]:
        return tuple(self._guide_topics[k] for k in sorted(self._guide_topics))

    def failures(self) -> tuple[ExtensionFailure, ...]:
        return tuple(self._failures)

    def failure_messages(self) -> tuple[str, ...]:
        return tuple(
            self.catalogue.render("core.23a", package=f.name, stage=f.stage, reason=f.reason)
            for f in self._failures
        )
