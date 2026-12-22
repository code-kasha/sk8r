"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/settings.md
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

SUPPORTED_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class SettingSpec:
    section: str
    key: str
    kind: str
    default: Any
    description: str
    owner: str = "core"
    choices: tuple[str, ...] = ()
    allow_empty: bool = False
    single_line: bool = False
    min_value: int | None = None
    max_value: int | None = None
    safety_rank: Callable[[Any], int] | None = None
    validator: Callable[[Any], str | None] | None = None

    @property
    def full_key(self) -> str:
        return f"{self.section}.{self.key}"


@dataclass(frozen=True)
class ResolvedSetting:
    section: str
    key: str
    value: Any
    source: str
    owner: str
    description: str
    is_safety: bool

    @property
    def full_key(self) -> str:
        return f"{self.section}.{self.key}"


@dataclass(frozen=True)
class LoadedSettings:
    values: dict[str, dict[str, Any]]
    sources: dict[str, dict[str, str]]
    message_overrides: dict[str, str]
    resolved: tuple[ResolvedSetting, ...]

    def get(self, section: str, key: str) -> Any:
        return self.values[section][key]

    def source_of(self, section: str, key: str) -> str:
        return self.sources[section][key]


def type_label(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, str):
        return "text"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "table"
    return type(value).__name__
