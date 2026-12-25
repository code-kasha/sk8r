"""
Written by: Claude Opus 5.6
Reviewed by: pending
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import json
import sys
from abc import ABC, abstractmethod
from inspect import getattr_static
from pathlib import Path
from typing import Any, BinaryIO, ClassVar, Self, TextIO, final

from sk8r.core.records.models import sanitize_display_text
from sk8r.trucks.shared.events import Blocked, Event, Moment, Reply
from sk8r.trucks.shared.targets import find_session_root
from sk8r.trucks.shared.writes import Refusal


class BaseTruck(ABC):
    """The least a truck needs: a name, reading an event, and giving an answer.

    Start from `StandardTruck` if your AI tool has hooks for file edits and commands. Start here,
    and add only the interfaces you can support, if it's unusual.
    """

    name: ClassVar[str]
    title: ClassVar[str]
    blocks_without_hook: ClassVar[bool]
    version: ClassVar[str] = "0.1.0"
    sees_every_tool: ClassVar[bool] = False
    max_input_bytes: ClassVar[int | None] = None
    max_reason_chars: ClassVar[int] = 600
    failure_note: ClassVar[str] = "the guard check failed, so this action is blocked ({kind}: {detail})."
    _needs: ClassVar[tuple[str, ...]] = ("name", "title", "blocks_without_hook")

    def __init_subclass__(cls, **kwargs: Any) -> None:
        """Refuse a class that replaces a part of the check that all trucks share."""
        super().__init_subclass__(**kwargs)
        for owner in cls.__mro__:
            for name, value in vars(owner).items():
                if getattr(value, "__final__", False) and getattr_static(cls, name) is not value:
                    raise TypeError(
                        f"{cls.__name__} can't replace `{owner.__name__}.{name}()`, because every truck "
                        "shares that check. Use `also_refuse()` to add a stricter rule."
                    )

    def __new__(cls) -> Self:
        """Name everything that is still missing, in one message."""
        needs = dict.fromkeys(name for owner in reversed(cls.__mro__) for name in vars(owner).get("_needs", ()))
        missing = [f"`{name}`" for name in needs if getattr(cls, name, None) in (None, "", (), {})]
        missing += [f"`{name}()`" for name in sorted(cls.__abstractmethods__)]
        if missing:
            raise TypeError(f"{cls.__name__} isn't finished. Still missing: {', '.join(missing)}.")
        return super().__new__(cls)

    @property
    def hook_command(self) -> str:
        """The program that the AI tool starts."""
        return f"sk8r-{self.name}-hook"

    @abstractmethod
    def read_event(self, payload: dict[str, Any]) -> Event:
        """Turn the tool's input into an `Event`. Raise an error for an event you don't know."""

    @abstractmethod
    def allow(self, event: Event) -> Reply:
        """Say that sk8r has no objection. The tool's own permission questions should still apply."""

    @abstractmethod
    def deny(self, event: Event, reason: str) -> Reply:
        """Block the action, and give the AI the reason."""

    def ask(self, event: Event) -> Reply:
        """Let the person decide. Blocks, unless your tool can ask them."""
        return self.deny(event, f"sk8r: {self.title} can't ask you about this, so it's blocked.")

    def add_note(self, event: Event, note: str) -> Reply:
        """Tell the AI something. The interfaces that need this ask you to write it."""
        return Reply({})

    def failed(self, error: Exception) -> Reply:
        """Block, because the check itself went wrong. Exit code 2 blocks in most tools."""
        note = self.failure_note.format(kind=type(error).__name__, detail=error)
        return Reply(exit_code=2, error=f"sk8r: {note}\n")

    def session_root(self, event: Event) -> Path | None:
        """The project folder the chat belongs to."""
        return find_session_root(event.folder)

    def also_refuse(self, event: Event) -> str | None:
        """Add a stricter rule: return a reason to block something the shared check lets through."""
        return None

    def is_command(self, event: Event) -> bool:
        """Whether this call runs a shell command that sk8r checks."""
        return False

    def is_edit(self, event: Event) -> bool:
        """Whether this call edits files that sk8r checks."""
        return False

    def _refuse_command(self, event: Event) -> Refusal | None:
        return None

    def _refuse_edit(self, event: Event) -> Refusal | None:
        return None

    def _must_ask(self, event: Event) -> bool:
        return False

    def _project_note(self, event: Event) -> str:
        return ""

    def _rule_note(self, event: Event) -> str:
        return ""

    def _rule_change(self, event: Event) -> str:
        return ""

    def _own_files(self) -> tuple[str, ...]:
        return ()

    @final
    def _check(self, event: Event) -> Reply:
        try:
            if self.is_command(event):
                refusal = self._refuse_command(event)
            elif self.is_edit(event):
                refusal = self._refuse_edit(event)
            else:
                refusal = None
            if refusal is None and (reason := self.also_refuse(event)):
                refusal = Refusal(reason)
        except Blocked as blocked:
            refusal = Refusal(str(blocked))
        if refusal is not None:
            reason = sanitize_display_text(refusal.text())[: self.max_reason_chars]
            return self.deny(event, f"sk8r: {reason or 'action denied.'}")
        return self.ask(event) if self._must_ask(event) else self.allow(event)

    @final
    def _answer(self, event: Event) -> Reply:
        if event.moment is Moment.BEFORE_TOOL:
            return self._check(event)
        note = ""
        if event.moment is Moment.AFTER_TOOL:
            note = self._rule_change(event)
        elif event.moment is Moment.CHAT_START:
            note = "\n\n".join(filter(None, (self._project_note(event), self._rule_note(event))))
        return self.add_note(event, note) if note else Reply({})

    @final
    def _read_payload(self, stream: BinaryIO | TextIO) -> dict[str, Any]:
        limit = self.max_input_bytes
        raw = stream.read() if limit is None else stream.read(limit + 1)
        if limit is not None and len(raw) > limit:
            raise ValueError("Hook payload exceeds the input limit.")
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise TypeError("Expected a JSON object.")
        return payload

    @final
    def main(
        self,
        stdin: BinaryIO | TextIO | None = None,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
        argv: list[str] | None = None,
    ) -> int:
        """Run the hook program: read one event, answer it, and block when anything goes wrong."""
        output = sys.stdout if stdout is None else stdout
        if "--check" in (sys.argv[1:] if argv is None else argv):
            output.write("ok\n")
            return 0
        moment = None
        try:
            event = self.read_event(self._read_payload(sys.stdin.buffer if stdin is None else stdin))
            moment = event.moment
            reply = self._answer(event)
            text = "" if reply.body is None else json.dumps(reply.body, ensure_ascii=True) + "\n"
        except Exception as error:
            reply = self.failed(error) if moment in (None, Moment.BEFORE_TOOL) else Reply({})
            text = "" if reply.body is None else json.dumps(reply.body, ensure_ascii=True) + "\n"
        output.write(text)
        (sys.stderr if stderr is None else stderr).write(reply.error)
        return reply.exit_code
