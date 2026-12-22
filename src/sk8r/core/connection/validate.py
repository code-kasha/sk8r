"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/connection.md
"""

from __future__ import annotations

from typing import Any

from sk8r.core.connection.models import (
    EXTENSION_API_VERSION,
    VALID_MOMENTS,
    CheckSpec,
    CommandSpec,
    Extension,
    GuideTopic,
    MomentSpec,
)
from sk8r.core.errors import ExtensionError
from sk8r.core.messages import MessageCatalogue
from sk8r.core.settings import SettingSpec
from sk8r.core.setup import SetupStep


def _validate_commands(ext_name: str, items: Any, existing: set[str]) -> None:
    seen: set[str] = set()
    for cmd in items:
        if not isinstance(cmd, CommandSpec) or not isinstance(cmd.name, str) or not cmd.name.strip() or not callable(cmd.handler):
            raise ExtensionError(f"Command declaration in `{ext_name}` is incomplete.")
        if cmd.name in existing or cmd.name in seen:
            raise ExtensionError(f"Command `{cmd.name}` is already registered.")
        seen.add(cmd.name)


def _validate_settings(ext_name: str, items: Any, existing: set[str]) -> None:
    seen: set[str] = set()
    for spec in items:
        if not isinstance(spec, SettingSpec) or not spec.section or not spec.key:
            raise ExtensionError(f"Setting declaration in `{ext_name}` is incomplete.")
        if spec.section == "messages":
            raise ExtensionError("Section `messages` is reserved.")
        if spec.full_key in existing or spec.full_key in seen:
            raise ExtensionError(f"Setting `{spec.full_key}` is already registered.")
        seen.add(spec.full_key)


def _validate_messages(ext_name: str, mapping: Any, catalogue: MessageCatalogue) -> None:
    if not isinstance(mapping, dict):
        raise ExtensionError(f"Messages in `{ext_name}` must be a mapping.")
    for msg_id, template in mapping.items():
        if not isinstance(msg_id, str) or not msg_id.strip() or not isinstance(template, str):
            raise ExtensionError(f"Invalid message entry `{msg_id}` in `{ext_name}`.")
        if catalogue.has(msg_id):
            raise ExtensionError(f"Message `{msg_id}` is already registered.")


def _validate_checks(ext_name: str, items: Any, existing: set[str]) -> None:
    seen: set[str] = set()
    for chk in items:
        if not isinstance(chk, CheckSpec) or not isinstance(chk.code, str) or not chk.code.strip() or not callable(chk.run):
            raise ExtensionError(f"Check declaration in `{ext_name}` is incomplete.")
        if chk.code in existing or chk.code in seen:
            raise ExtensionError(f"Check `{chk.code}` is already registered.")
        seen.add(chk.code)


def _validate_steps(ext_name: str, items: Any, existing: set[str]) -> None:
    seen: set[str] = set()
    for step in items:
        if not isinstance(step, SetupStep) or not isinstance(step.step_id, str) or not step.step_id.strip() or not callable(step.plan_fn):
            raise ExtensionError(f"Setup step declaration in `{ext_name}` is incomplete.")
        if step.step_id in existing or step.step_id in seen:
            raise ExtensionError(f"Setup step `{step.step_id}` is already registered.")
        seen.add(step.step_id)


def _validate_moments(ext_name: str, items: Any) -> None:
    for mom in items:
        if not isinstance(mom, MomentSpec) or mom.moment not in VALID_MOMENTS or not callable(mom.handler):
            raise ExtensionError(f"Moment `{getattr(mom, 'moment', None)}` in `{ext_name}` isn't supported.")


def _validate_guide_topic(ext_name: str, topic: Any, existing: set[str]) -> None:
    if topic is None:
        return
    if (
        not isinstance(topic, GuideTopic)
        or not isinstance(topic.slug, str)
        or not topic.slug.strip()
        or not isinstance(topic.title, str)
        or not topic.title.strip()
    ):
        raise ExtensionError(f"Guide topic in `{ext_name}` is incomplete.")
    if topic.slug in existing:
        raise ExtensionError(f"Guide topic `{topic.slug}` is already registered.")


def validate_extension(
    ext: object,
    *,
    existing_extensions: set[str],
    existing_commands: set[str],
    existing_settings: set[str],
    existing_checks: set[str],
    existing_steps: set[str],
    existing_guides: set[str],
    catalogue: MessageCatalogue,
) -> Extension:
    if not isinstance(ext, Extension):
        raise ExtensionError("Extension object must be an `Extension` instance.")
    raw_name: Any = ext.name
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise ExtensionError("Extension name can't be empty.")
    if raw_name in existing_extensions:
        raise ExtensionError(f"Extension `{raw_name}` is already registered.")
    if isinstance(ext.api_version, bool) or ext.api_version != EXTENSION_API_VERSION:
        raise ExtensionError(
            f"Extension `{raw_name}` targets API version {ext.api_version}; this core supports {EXTENSION_API_VERSION}."
        )

    _validate_commands(raw_name, ext.commands, existing_commands)
    _validate_settings(raw_name, ext.settings, existing_settings)
    _validate_messages(raw_name, ext.messages, catalogue)
    _validate_checks(raw_name, ext.checks, existing_checks)
    _validate_steps(raw_name, ext.setup_steps, existing_steps)
    _validate_moments(raw_name, ext.moments)
    _validate_guide_topic(raw_name, ext.guide_topic, existing_guides)
    return ext
