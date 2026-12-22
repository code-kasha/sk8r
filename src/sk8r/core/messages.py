"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-21
Docs: src/sk8r/docs/code/core/messages.md
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from sk8r.core.errors import Sk8rError


def _load_core_messages() -> dict[str, str]:
    path = Path(__file__).with_name("messages.toml")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    raw = data.get("messages", {})
    return {str(k): str(v) for k, v in raw.items()}


class MessageCatalogue:
    def __init__(self) -> None:
        self._defaults: dict[str, str] = {}
        self._owners: dict[str, str] = {}
        self._overrides: dict[str, str] = {}
        self.register(_load_core_messages(), owner="core")

    def register(self, messages: dict[str, str], *, owner: str) -> None:
        for msg_id, template in messages.items():
            if not isinstance(msg_id, str) or not msg_id.strip():
                raise Sk8rError(f"Message ID from `{owner}` can't be empty.")
            if not isinstance(template, str):
                raise Sk8rError(f"Message `{msg_id}` from `{owner}` should be text.")
            existing_owner = self._owners.get(msg_id)
            if existing_owner is not None and existing_owner != owner:
                raise Sk8rError(
                    f"Message `{msg_id}` is already owned by `{existing_owner}`; `{owner}` can't replace it."
                )
            self._defaults[msg_id] = template
            self._owners[msg_id] = owner

    def apply_user_overrides(self, overrides: dict[str, str]) -> None:
        self._overrides = dict(overrides)

    def known_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._defaults))

    def has(self, msg_id: str) -> bool:
        return msg_id in self._defaults

    def clone(self) -> MessageCatalogue:
        copy = MessageCatalogue()
        copy._defaults = dict(self._defaults)
        copy._owners = dict(self._owners)
        return copy

    def render(self, msg_id: str, **kwargs: object) -> str:
        if msg_id not in self._defaults:
            raise Sk8rError(f"Unknown message ID `{msg_id}`.")
        template = self._overrides.get(msg_id, self._defaults[msg_id])
        try:
            return template.format(**kwargs)
        except (KeyError, ValueError, IndexError, AttributeError):
            return self._defaults[msg_id].format(**kwargs)

    def render_for_log(self, msg_id: str, **kwargs: object) -> str:
        if msg_id not in self._defaults:
            raise Sk8rError(f"Unknown message ID `{msg_id}`.")
        return self._defaults[msg_id].format(**kwargs)
