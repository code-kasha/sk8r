"""
Written by: Claude Opus 5.6, Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from sk8r.core.errors import ConcurrentChangeError, SetupError
from sk8r.core.paths import resolve_project_path

if TYPE_CHECKING:
    from sk8r.core.safewrite.snapshot import FileSnapshot

MAX_FILE_BYTES = 1024 * 1024
READY = "ready"
MISSING = "missing"
OUTDATED = "outdated"
CHANGED = "changed"


def read_installed(root: Path, relative_path: str) -> tuple[FileSnapshot, bytes | None]:
    from sk8r.core.safewrite.snapshot import sha256_bytes, snapshot_file

    path = resolve_project_path(root, relative_path)
    snapshot = snapshot_file(path, include_hash=False)
    if not snapshot.exists:
        return snapshot, None
    with path.open("rb") as stream:
        data = stream.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise SetupError(f"{relative_path} is over the setup size limit.")
    checked = snapshot_file(path)
    if not snapshot.matches_metadata(checked) or sha256_bytes(data) != checked.sha256:
        raise ConcurrentChangeError(f"{relative_path} changed while it was being read. Run setup again.")
    return checked, data


@dataclass(frozen=True)
class HookFile:
    """A file that belongs to sk8r. Setup writes all of it, and Doctor says when it changed."""

    path: str
    content: bytes
    description: str = "Write the sk8r hook file"
    is_guard: bool = True
    update_note: str = "Replace the existing file"
    previous_hashes: tuple[str, ...] = ()

    def wanted(self, existing: bytes | None) -> bytes:
        """What the file should hold. A copy with Windows line endings is fine as it is."""
        return existing if existing is not None and self.state_of(existing) == READY else self.content

    def state_of(self, existing: bytes | None) -> str:
        """Whether the installed copy is ready, missing, outdated or changed."""
        if existing is None:
            return MISSING
        normalized = existing.replace(b"\r\n", b"\n")
        if normalized == self.content.replace(b"\r\n", b"\n"):
            return READY
        from sk8r.core.safewrite.snapshot import sha256_bytes

        return OUTDATED if sha256_bytes(normalized) in self.previous_hashes else CHANGED


@dataclass(frozen=True, init=False)
class SkillFile:
    """Keep the path available to Guard without reading optional workflow instructions."""

    path: str
    description: str
    is_guard: bool
    update_note: str
    _source: HookFile | Callable[[], HookFile]

    def __init__(
        self,
        path: str,
        content: bytes | Callable[[], HookFile],
        description: str = "Write the sk8r workflow skill",
        is_guard: bool = False,
        update_note: str = "Replace the existing file",
        previous_hashes: tuple[str, ...] = (),
    ) -> None:
        source = content if callable(content) else HookFile(path, content, previous_hashes=previous_hashes)
        object.__setattr__(self, "path", path)
        object.__setattr__(self, "description", description)
        object.__setattr__(self, "is_guard", is_guard)
        object.__setattr__(self, "update_note", update_note)
        object.__setattr__(self, "_source", source)

    def _file(self) -> HookFile:
        return self._source() if callable(self._source) else self._source

    @property
    def content(self) -> bytes:
        return self._file().content

    @property
    def previous_hashes(self) -> tuple[str, ...]:
        return self._file().previous_hashes

    def wanted(self, existing: bytes | None) -> bytes:
        return self._file().wanted(existing)

    def state_of(self, existing: bytes | None) -> str:
        return self._file().state_of(existing)


@dataclass(frozen=True)
class SettingsFile:
    """A file that belongs to the person. sk8r adds its part and keeps the rest.

    `merge` takes the current content and returns the new one, or the same bytes if nothing has to
    change. `state` says what is installed now: "ready", "missing", "outdated" or "changed".
    """

    path: str
    merge: Callable[[bytes | None], bytes]
    state: Callable[[bytes | None], str]
    description: str = "Add the sk8r hooks to the project settings"
    is_guard: bool = True
    update_note: str = "Add or refresh the sk8r hooks; keep every other setting"

    def wanted(self, existing: bytes | None) -> bytes:
        """What the file should hold after setup."""
        merged = self.merge(existing)
        if len(merged) > MAX_FILE_BYTES:
            raise SetupError(f"Adding sk8r would take {self.path} over the setup size limit.")
        return merged

    def state_of(self, existing: bytes | None) -> str:
        """Whether sk8r's part is ready, missing, outdated or changed."""
        wanted = self.wanted(existing)
        state = self.state(existing)
        return OUTDATED if state == READY and wanted != existing else state


InstalledFile = HookFile | SkillFile | SettingsFile
