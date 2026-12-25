"""
Written by: Claude Opus 5.6
Reviewed by: pending
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

from abc import abstractmethod
from typing import Any, ClassVar, final

from sk8r.core.errors import UnsafePathError
from sk8r.trucks.shared.base import BaseTruck
from sk8r.trucks.shared.events import Blocked, Event, is_list_of
from sk8r.trucks.shared.targets import resolve_write_target
from sk8r.trucks.shared.writes import ModelClaim, Refusal, refuse_writes

_NO_FILE = "could not identify the target file of this write."
_NOT_ONE_FILE = "could not identify an unambiguous target file path for this write tool call."


def _names(method: str, value: tuple[str, ...]) -> tuple[str, ...]:
    if not is_list_of(value, str):
        raise Blocked(f"this truck has a mistake. `{method}()` has to return a list of text, such as (value,).")
    return tuple(value)


class EditGuard(BaseTruck):
    """Checks file edits before they happen.

    Fill in which tools edit files, which files an edit touches, and which model asks. sk8r finds
    the project that owns each file and applies its agreement.

    The settings start strict. Set `accepts_relative_paths` when the tool sends paths that start
    from `Event.cwd`. Set `stays_in_project` to False when the tool edits its own notes outside the
    project and has its own permission for that.
    """

    edit_tools: ClassVar[tuple[str, ...]]
    accepts_relative_paths: ClassVar[bool] = False
    stays_in_project: ClassVar[bool] = True
    one_file_per_edit: ClassVar[bool] = False
    matches_model_value_only: ClassVar[bool] = False
    unsafe_target: ClassVar[str] = "unsafe write target. {reason}"
    missing_model: ClassVar[tuple[str, str]] = (
        "The AI tool did not report the active model.",
        "Ask the user to update it or start a new session.",
    )
    _needs: ClassVar[dict[str, Any]] = {"edit_tools": str}

    @abstractmethod
    def edited_files(self, event: Event) -> tuple[str, ...]:
        """Every path this edit touches, as the tool wrote it. Include both ends of a move."""

    @abstractmethod
    def model_names(self, event: Event) -> tuple[str, ...]:
        """The names to look up in the agreement, or nothing if the tool doesn't say."""

    def is_auto_model(self, event: Event) -> bool:
        """Whether the tool picks the model itself. The person is then asked about each edit."""
        return False

    @final
    def is_edit(self, event: Event) -> bool:
        """Whether to check this call as an edit. When in doubt, it is one."""
        return not self.sees_every_tool or event.tool in self.edit_tools or event.edits_files

    @final
    def _must_ask(self, event: Event) -> bool:
        return not self.is_command(event) and self.is_edit(event) and self.is_auto_model(event)

    @final
    def _refuse_edit(self, event: Event) -> Refusal | None:
        no_target = Refusal(_NOT_ONE_FILE if self.one_file_per_edit else _NO_FILE)
        cwd = event.cwd if self.accepts_relative_paths else None
        try:
            paths = _names("edited_files", self.edited_files(event))
            if not paths:
                return no_target
            root = self.session_root(event)
            found = [
                resolve_write_target(
                    path, root, cwd, stay_inside=self.stays_in_project, own_files=self._own_files()
                )
                for path in paths
            ]
        except (UnsafePathError, OSError) as error:
            return Refusal(self.unsafe_target.format(reason=error))
        targets = [target for target in found if target is not None]
        if self.one_file_per_edit and len({target.path for target in targets}) + found.count(None) != 1:
            return no_target
        claim = ModelClaim(
            _names("model_names", self.model_names(event)),
            self.missing_model,
            values_only=self.matches_model_value_only,
            is_auto=self.is_auto_model(event),
        )
        return refuse_writes(targets, claim, own_files=self._own_files())
