"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from sk8r.cli.extensions.guard import run_contained, safe_text
from sk8r.core.connection.models import (
    CheckSpec,
    CommandSpec,
    Extension,
    GuideTopic,
    MomentDecision,
    MomentSpec,
)
from sk8r.core.errors import ExtensionError
from sk8r.core.safewrite.snapshot import FileSnapshot
from sk8r.core.settings.models import SettingSpec
from sk8r.core.setup.models import PlannedAction, SetupStep


def _is_a(obj: Any, cls: type[Any] | tuple[type[Any], ...]) -> bool:
    return issubclass(type(obj), cls)


def _plain_str(val: Any, label: str) -> str:
    if not _is_a(val, str):
        raise ExtensionError(f"Extension field `{label}` must be a string.")
    return str.__str__(val)


def _plain_opt_str(val: Any, label: str) -> str | None:
    return None if val is None else _plain_str(val, label)


def _plain_int(val: Any, label: str) -> int:
    if _is_a(val, bool) or not _is_a(val, int):
        raise ExtensionError(f"Extension field `{label}` must be an integer.")
    raw = int.__int__(val)
    str(raw)
    return raw


def _plain_str_tuple(val: Any, label: str) -> tuple[str, ...]:
    if _is_a(val, (str, bytes, bytearray)) or not isinstance(val, Iterable):
        raise ExtensionError(f"Extension field `{label}` must be an iterable of strings.")
    return tuple(_plain_str(item, label) for item in val)


def _plain_default(val: Any, _seen: set[int] | None = None) -> Any:
    if val is None:
        return None
    if _is_a(val, bool):
        return bool(val)
    if _is_a(val, int):
        return _plain_int(val, "default")
    if _is_a(val, str):
        return str.__str__(val)
    if _is_a(val, float):
        raw = float.__float__(val)
        if not math.isfinite(raw):
            raise ExtensionError("Extension setting default must be a finite float.")
        return raw
    seen = set() if _seen is None else _seen
    if _is_a(val, (list, tuple, dict)):
        obj_id = id(val)
        if obj_id in seen:
            raise ExtensionError("Extension setting default contains a cycle.")
        seen.add(obj_id)
        try:
            if _is_a(val, dict):
                return {_plain_str(k, "default"): _plain_default(v, seen) for k, v in val.items()}
            items = [_plain_default(item, seen) for item in val]
            return tuple(items) if _is_a(val, tuple) else items
        finally:
            seen.remove(obj_id)
    raise ExtensionError("Extension setting default has an unsupported type.")


def _sanitize_before_action(outcome: Any) -> Any:
    if _is_a(outcome, MomentDecision):
        allowed = bool(outcome.allowed)
        raw_owner, raw_reason = outcome.owner, outcome.reason
        owner = safe_text(raw_owner, "") if raw_owner else ""
        if not allowed:
            reason = safe_text(raw_reason, "blocked by extension") if raw_reason else "blocked by extension"
        else:
            reason = safe_text(raw_reason, "") if raw_reason else ""
        return MomentDecision(allowed=allowed, owner=owner, reason=reason)
    if outcome is False:
        return False
    if _is_a(outcome, dict):
        if outcome.get("allowed") is False or outcome.get("allow") is False:
            raw_reason = outcome.get("reason")
            reason = safe_text(raw_reason, "blocked by extension") if raw_reason else "blocked by extension"
            return {"allowed": False, "reason": reason}
        return True
    return None


def _sanitize_check_result(result: Any) -> Any:
    if not _is_a(result, dict):
        return None
    out: dict[str, Any] = {}
    for key in ("status", "path", "fix_hint"):
        val = result.get(key)
        if _is_a(val, str):
            out[key] = str.__str__(val)
    for key in ("group", "summary", "message"):
        val = result.get(key)
        if val is not None:
            out[key] = safe_text(val, "")
    if _is_a(notes := result.get("notes"), (list, tuple)):
        out["notes"] = [safe_text(note, "") for note in notes]
    return out


def _sanitize_snapshot(snap: Any) -> FileSnapshot | None:
    if snap is None:
        return None
    if not _is_a(snap, FileSnapshot):
        raise ExtensionError("PlannedAction.before_snapshot must be a FileSnapshot or None.")
    return FileSnapshot(
        bool(snap.exists), _plain_int(snap.size, "snapshot.size"),
        _plain_int(snap.mtime_ns, "snapshot.mtime_ns"), _plain_int(snap.dev, "snapshot.dev"),
        _plain_int(snap.ino, "snapshot.ino"), _plain_opt_str(snap.sha256, "snapshot.sha256"),
    )


def _sanitize_setup_actions(result: Any) -> tuple[PlannedAction, ...]:
    if result is None or _is_a(result, (str, bytes, bytearray)) or not isinstance(result, Iterable):
        raise ExtensionError("Extension setup step must return an iterable of PlannedAction.")
    actions: list[PlannedAction] = []
    for item in result:
        if not _is_a(item, PlannedAction):
            raise ExtensionError("Extension setup step must return PlannedAction items.")
        raw_ext, raw_content = item.external_path, item.content
        ext_path = None if raw_ext is None else Path(safe_text(raw_ext, ""))
        if raw_content is None:
            content: bytes | None = None
        elif _is_a(raw_content, bytes):
            content = bytes(memoryview(raw_content))
        else:
            raise ExtensionError("PlannedAction.content must be bytes or None.")
        actions.append(
            PlannedAction(
                _plain_str(item.step_id, "step_id"), _plain_str(item.owner, "owner"),
                _plain_str(item.description, "description"), _plain_str(item.kind, "kind"),
                _plain_opt_str(item.relative_path, "relative_path"), bool(item.local_state),
                ext_path, content, _sanitize_snapshot(item.before_snapshot),
                bool(item.already_done), _plain_str_tuple(item.changes, "changes"),
            )
        )
    return tuple(actions)


def _sanitize_safety_rank(result: Any) -> int:
    return _plain_int(result, "safety_rank")


def _sanitize_validator(result: Any) -> str | None:
    return None if result is None else safe_text(result, "invalid value")


def _wrap_cb(
    fn: Callable[..., Any],
    trusted_paths: list[str],
    label: str,
    *,
    json_mode: bool,
    sanitize: Callable[[Any], Any] | None = None,
) -> Callable[..., Any]:
    def _wrapped(*args: Any, **kwargs: Any) -> Any:
        def _call() -> Any:
            result = fn(*args, **kwargs)
            return sanitize(result) if sanitize is not None else result

        return run_contained(_call, trusted_paths, label, json_mode=json_mode)

    return _wrapped


def _iter_specs(items: Any, label: str) -> list[Any]:
    if _is_a(items, (str, bytes, bytearray)) or not isinstance(items, Iterable):
        raise ExtensionError(f"Extension field `{label}` must be an iterable.")
    return list(items)


def _normalize_settings(
    ext_name: str, items: Any, wrap: Callable[..., Callable[..., Any]]
) -> tuple[SettingSpec, ...]:
    out: list[SettingSpec] = []
    for s in _iter_specs(items, "settings"):
        if not _is_a(s, SettingSpec):
            raise ExtensionError(f"Setting declaration in `{ext_name}` is incomplete.")
        sec, key = _plain_str(s.section, "section"), _plain_str(s.key, "key")
        full = f"{sec}.{key}"
        raw_rank, raw_val = s.safety_rank, s.validator
        raw_min, raw_max = s.min_value, s.max_value
        rank = wrap(raw_rank, f"setting `{full}` safety_rank", _sanitize_safety_rank) if callable(raw_rank) else None
        val = wrap(raw_val, f"setting `{full}` validator", _sanitize_validator) if callable(raw_val) else None
        out.append(
            SettingSpec(
                sec, key, _plain_str(s.kind, "kind"), _plain_default(s.default),
                _plain_str(s.description, "description"), ext_name, _plain_str_tuple(s.choices, "choices"),
                bool(s.allow_empty), bool(s.single_line),
                None if raw_min is None else _plain_int(raw_min, "min_value"),
                None if raw_max is None else _plain_int(raw_max, "max_value"),
                rank, val,
            )
        )
    return tuple(out)


def wrap_extension(ext: Extension, trusted_paths: list[str], *, json_mode: bool = False) -> Extension:
    def wrap(
        fn: Callable[..., Any], label: str, sanitize: Callable[[Any], Any] | None = None
    ) -> Callable[..., Any]:
        return _wrap_cb(fn, trusted_paths, label, json_mode=json_mode, sanitize=sanitize)

    ext_name = _plain_str(ext.name, "name")
    version = safe_text(ext.version, "0.1.0")
    api_version = _plain_int(ext.api_version, "api_version")

    commands: list[CommandSpec] = []
    for c in _iter_specs(ext.commands, "commands"):
        if not _is_a(c, CommandSpec):
            raise ExtensionError(f"Command declaration in `{ext_name}` is incomplete.")
        handler = c.handler
        if not callable(handler):
            raise ExtensionError(f"Command declaration in `{ext_name}` is incomplete.")
        cname = _plain_str(c.name, "command.name")
        commands.append(
            CommandSpec(cname, _plain_str(c.summary, "command.summary"), wrap(handler, f"extension command `{cname}`"), ext_name, _plain_str_tuple(c.options, "command.options"))
        )

    checks: list[CheckSpec] = []
    for chk in _iter_specs(ext.checks, "checks"):
        if not _is_a(chk, CheckSpec):
            raise ExtensionError(f"Check declaration in `{ext_name}` is incomplete.")
        run_fn = chk.run
        if not callable(run_fn):
            raise ExtensionError(f"Check declaration in `{ext_name}` is incomplete.")
        code = _plain_str(chk.code, "check.code")
        checks.append(CheckSpec(code, _plain_str(chk.title, "check.title"), wrap(run_fn, f"extension check `{code}`", _sanitize_check_result), ext_name))

    steps: list[SetupStep] = []
    for st in _iter_specs(ext.setup_steps, "setup_steps"):
        if not _is_a(st, SetupStep):
            raise ExtensionError(f"Setup step declaration in `{ext_name}` is incomplete.")
        plan_fn = st.plan_fn
        if not callable(plan_fn):
            raise ExtensionError(f"Setup step declaration in `{ext_name}` is incomplete.")
        sid = _plain_str(st.step_id, "step_id")
        steps.append(SetupStep(sid, ext_name, _plain_str(st.title, "step.title"), wrap(plan_fn, f"extension setup step `{sid}`", _sanitize_setup_actions)))

    moments: list[MomentSpec] = []
    for m in _iter_specs(ext.moments, "moments"):
        if not _is_a(m, MomentSpec):
            raise ExtensionError(f"Moment declaration in `{ext_name}` is incomplete.")
        m_handler = m.handler
        if not callable(m_handler):
            raise ExtensionError(f"Moment declaration in `{ext_name}` is incomplete.")
        mname = _plain_str(m.moment, "moment")
        sanitizer = _sanitize_before_action if mname == "before_action" else (lambda _: None)
        moments.append(MomentSpec(mname, wrap(m_handler, f"extension `{ext_name}` moment `{mname}`", sanitizer), ext_name))

    if not _is_a(ext.messages, dict):
        raise ExtensionError(f"Messages in `{ext_name}` must be a mapping.")
    messages = {_plain_str(k, "messages"): _plain_str(v, "messages") for k, v in ext.messages.items()}

    topic: GuideTopic | None = None
    t = ext.guide_topic
    if t is not None:
        if not _is_a(t, GuideTopic):
            raise ExtensionError(f"Guide topic in `{ext_name}` is incomplete.")
        topic = GuideTopic(
            _plain_str(t.slug, "guide.slug"), _plain_str(t.title, "guide.title"),
            _plain_str(t.summary, "guide.summary"), _plain_str(t.content, "guide.content"), ext_name,
        )

    return Extension(
        ext_name, version, api_version, tuple(commands),
        _normalize_settings(ext_name, ext.settings, wrap),
        messages, tuple(checks), tuple(steps), tuple(moments), topic,
    )
