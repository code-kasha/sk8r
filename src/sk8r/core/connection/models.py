"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/connection.md
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sk8r.core.settings import SettingSpec
from sk8r.core.setup import SetupStep

EXTENSION_API_VERSION = 1
VALID_MOMENTS = frozenset({"chat_start", "user_message", "before_action", "after_action"})


@dataclass(frozen=True)
class MomentDecision:
    allowed: bool
    owner: str = ""
    reason: str = ""
    results: tuple[tuple[str, Any], ...] = ()


@dataclass(frozen=True)
class CommandSpec:
    name: str
    summary: str
    handler: Callable[[tuple[str, ...]], Any]
    owner: str = ""
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class CheckSpec:
    code: str
    title: str
    run: Callable[[dict[str, Any]], dict[str, Any]]
    owner: str = ""


@dataclass(frozen=True)
class MomentSpec:
    moment: str
    handler: Callable[[dict[str, Any]], Any]
    owner: str = ""


@dataclass(frozen=True)
class GuideTopic:
    slug: str
    title: str
    summary: str
    content: str
    owner: str = ""


@dataclass(frozen=True)
class Extension:
    name: str
    version: str = "0.1.0"
    api_version: int = EXTENSION_API_VERSION
    commands: tuple[CommandSpec, ...] = ()
    settings: tuple[SettingSpec, ...] = ()
    messages: dict[str, str] = field(default_factory=dict)
    checks: tuple[CheckSpec, ...] = ()
    setup_steps: tuple[SetupStep, ...] = ()
    moments: tuple[MomentSpec, ...] = ()
    guide_topic: GuideTopic | None = None


@dataclass(frozen=True)
class ExtensionFailure:
    name: str
    stage: str
    reason: str
