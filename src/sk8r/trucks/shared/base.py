"""
Written by: Claude Opus 5.6, Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Grok 4.5, Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import json
import sys
from abc import ABC, abstractmethod
from contextlib import suppress
from pathlib import Path
from typing import Any, BinaryIO, ClassVar, Self, TextIO, final

from sk8r.core.errors import UnsafePathError
from sk8r.trucks.shared.events import Blocked, Event, Moment, Reply, is_list_of
from sk8r.trucks.shared.explanations import Refusal, from_blocked, unavailable, unsafe_target
from sk8r.trucks.shared.targets import find_session_root


def _render(reply: Reply) -> tuple[Reply, str]:
    if not isinstance(reply, Reply) or type(reply.exit_code) is not int or not isinstance(reply.error, str):
        raise TypeError("A truck has to answer with a Reply.")
    return reply, "" if reply.body is None else json.dumps(reply.body, ensure_ascii=True) + "\n"


def _write(stream: TextIO, text: str) -> bool:
    try:
        try:
            stream.write(text)
        except UnicodeEncodeError:
            stream.write(text.encode("ascii", "backslashreplace").decode("ascii"))
        stream.flush()
    except (OSError, ValueError):
        return not text
    return True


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
    allow_custom_refusal_text: ClassVar[bool] = False
    max_reason_chars: ClassVar[int] = 600
    _needs: ClassVar[dict[str, Any]] = {"name": None, "title": None, "blocks_without_hook": None}

    def __init_subclass__(cls, **kwargs: Any) -> None:
        """Refuse a class that replaces a part of the check that all trucks share."""
        super().__init_subclass__(**kwargs)
        for owner in cls.__mro__:
            for name, value in vars(owner).items():
                if getattr(value, "__final__", False):
                    found = next((vars(base)[name] for base in cls.__mro__ if name in vars(base)), None)
                    if found is not value:
                        raise TypeError(
                            f"{cls.__name__} can't replace `{owner.__name__}.{name}()`, because every truck "
                            "shares that check. Use `also_refuse()` to add a stricter rule."
                        )

    def __new__(cls) -> Self:
        """Name everything that is still missing, in one message."""
        needs = {k: kind for owner in reversed(cls.__mro__) for k, kind in vars(owner).get("_needs", {}).items()}
        missing = [f"`{name}`" for name in needs if getattr(cls, name, None) in (None, "", (), [])]
        missing += [f"`{name}()`" for name in sorted(cls.__abstractmethods__)]
        if missing:
            raise TypeError(f"{cls.__name__} isn't finished. Still missing: {', '.join(missing)}.")
        for name, kind in needs.items():
            if kind is not None and not is_list_of(getattr(cls, name), kind):
                raise TypeError(
                    f"`{name}` in {cls.__name__} has to be a list. Even one item needs a comma: "
                    f"{name} = (value,)"
                )
        return super().__new__(cls)

    def __setattr__(self, name: str, value: object) -> None:
        """Settings and methods belong in the class, where they are checked."""
        if hasattr(type(self), name):
            raise TypeError(f"Set `{name}` in the class {type(self).__name__}, not on the finished truck.")
        super().__setattr__(name, value)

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
        refusal = Refusal(
            f"{self.title} cannot ask you to confirm this action.",
            "The owner switches the AI tool to an active named model listed in sk8r.toml.",
            message_id="guard.missing_model",
        )
        return self.deny(event, self.clean_reason(refusal.text("Action", self._reason_limit())))

    def add_note(self, event: Event, note: str) -> Reply:
        """Tell the AI something. The interfaces that need this ask you to write it."""
        return Reply({})

    def _reason_limit(self) -> int:
        return max(0, self.max_reason_chars - len("sk8r: "))

    def failed(self, error: Exception) -> Reply:
        """Block, because the check itself went wrong. Exit code 2 blocks in most tools."""
        return Reply(exit_code=2, error=f"{self.failure_reason()}\n")

    def failure_reason(self) -> str:
        """A bounded, display-safe explanation when the guard check itself fails."""
        return self.clean_reason(unavailable(self.name).text("Action", self._reason_limit()))

    @final
    def clean_reason(self, text: str) -> str:
        """A reason that is safe to show: one short text, without control characters."""
        from sk8r.core.records.models import sanitize_display_text

        clean = sanitize_display_text(text)[: self._reason_limit()]
        return f"sk8r: {clean or 'action denied.'}"

    def session_root(self, event: Event) -> Path | None:
        """The project folder the chat belongs to."""
        return find_session_root(event.folder)

    def also_refuse(self, event: Event) -> str | None:
        """Return None for no objection. Any string blocks, with a generic reason if blank."""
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
    def _custom_text_enabled(self) -> bool:
        return vars(type(self)).get("allow_custom_refusal_text") is True

    @final
    def _check(self, event: Event) -> Reply:
        operation = "Action"
        try:
            if self.is_command(event):
                operation = "Command"
                refusal = self._refuse_command(event)
            elif self.is_edit(event):
                operation = "Write"
                refusal = self._refuse_edit(event)
            else:
                refusal = None
            if refusal is None and (reason := self.also_refuse(event)) is not None:
                refusal = Refusal(reason if self._custom_text_enabled() else "")
        except Blocked as blocked:
            refusal = from_blocked(blocked, custom=self._custom_text_enabled())
        if refusal is not None:
            return self.deny(event, self.clean_reason(refusal.text(operation, self._reason_limit())))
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
            reply, text = _render(self._answer(event))
        except (Exception, SystemExit) as error:
            may_block = moment in (None, Moment.BEFORE_TOOL)
            reply, text = self._block_after(error) if may_block else _render(Reply({}))
        _write(sys.stderr if stderr is None else stderr, reply.error)
        return reply.exit_code if _write(output, text) else 2

    @final
    def _block_after(self, error: BaseException) -> tuple[Reply, str]:
        reason = (
            "[guard.unavailable] Action blocked. The guard check failed. "
            "Run sk8r doctor with --ext and the AI tool's name. Agent: stop, report this, and don't work around it."
        )
        if isinstance(error, (Blocked, UnsafePathError)):
            with suppress(Exception, SystemExit):
                refusal = (
                    from_blocked(error, custom=self._custom_text_enabled())
                    if isinstance(error, Blocked) else unsafe_target(error)
                )
                note = self.clean_reason(refusal.text("Action", self._reason_limit()))
                return _render(self.deny(Event(Moment.BEFORE_TOOL), note))
        for block in (
            lambda: self.failed(error if isinstance(error, Exception) else RuntimeError(repr(error))),
            lambda: self.deny(Event(Moment.BEFORE_TOOL), f"sk8r: {reason}"),
        ):
            with suppress(Exception, SystemExit):
                return _render(block())
        return Reply(exit_code=2, error=f"sk8r: {reason}\n"), ""
