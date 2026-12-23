"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Carbon (High), Gemini Helium (High)
Date: 2026-12-24
Docs: src/sk8r/docs/code/handoff.md
"""

from __future__ import annotations

import stat
from pathlib import Path

from sk8r.core.errors import (
    HandoffError,
    HandoffNotFoundError,
    NonRegularFileError,
    SymlinkRefusedError,
)
from sk8r.core.paths import inspect_link_state, resolve_project_path, resolve_state_dir
from sk8r.core.safewrite import SafeFileWriter
from sk8r.core.safewrite.snapshot import FileSnapshot, snapshot_file
from sk8r.handoff.adapters.markdown.codec import (
    parse_handoff_markdown,
    parse_handoff_summary,
    render_handoff_markdown,
)
from sk8r.handoff.models import (
    HANDOFF_ID_RE,
    Handoff,
    HandoffSummary,
    validate_handoff,
    validate_handoff_id,
    validate_handoff_status,
)
from sk8r.handoff.protocol import register_storage_backend

DEFAULT_HANDOFFS_REL = ".sk8r/handoffs"
HANDOFFS_IGNORE_CONTENT = (
    "# Written by sk8r: handoffs stay out of Git unless `share_handoffs = true` is set under\n"
    "# `[project]` in sk8r.toml. Other files in this folder are not affected.\n"
    "/.gitignore\n"
    "/.sk8r-*.tmp\n"
    f"/{'[0-9]' * 8}T{'[0-9]' * 6}Z-{'[a-f0-9]' * 6}*.md\n"
).encode()
_MAX_HEADER_BYTES = 8192
_MAX_HANDOFF_BYTES = 131072


def _read_header_block(path: Path) -> str:
    if inspect_link_state(path):
        raise SymlinkRefusedError(f"Refused symlink handoff file: {path}")
    try:
        st = path.lstat()
    except OSError as exc:
        raise HandoffError(f"Could not stat handoff file `{path.name}`: {exc}") from exc
    if not stat.S_ISREG(st.st_mode):
        raise NonRegularFileError(f"Refused non-regular handoff file: {path}")
    chunks: list[str] = []
    seen_bytes = 0
    delim_count = 0
    try:
        with path.open("rb") as fh:
            for raw_line in fh:
                seen_bytes += len(raw_line)
                if seen_bytes > _MAX_HEADER_BYTES:
                    raise HandoffError(f"Handoff header exceeds {_MAX_HEADER_BYTES} bytes: {path.name}")
                line = raw_line.decode("utf-8")
                chunks.append(line)
                if line.strip() == "---":
                    delim_count += 1
                    if delim_count == 2:
                        break
    except (OSError, UnicodeDecodeError) as exc:
        raise HandoffError(f"Could not read handoff header `{path.name}`: {exc}") from exc
    return "".join(chunks)


def _read_full_text(path: Path) -> str:
    if inspect_link_state(path):
        raise SymlinkRefusedError(f"Refused symlink handoff file: {path}")
    try:
        st = path.lstat()
    except OSError as exc:
        raise HandoffError(f"Could not stat handoff file `{path.name}`: {exc}") from exc
    if not stat.S_ISREG(st.st_mode):
        raise NonRegularFileError(f"Refused non-regular handoff file: {path}")
    if st.st_size > _MAX_HANDOFF_BYTES:
        raise HandoffError(f"Handoff file exceeds {_MAX_HANDOFF_BYTES} bytes: {path.name}")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise HandoffError(f"Could not read handoff file `{path.name}`: {exc}") from exc


class MarkdownHandoffStorage:
    def __init__(
        self,
        project_root: Path,
        *,
        handoffs_rel: str = DEFAULT_HANDOFFS_REL,
        state_dir: Path | None = None,
        writer: SafeFileWriter | None = None,
        local_mode: bool = False,
    ) -> None:
        self.project_root = Path(project_root).resolve(strict=False)
        self.state_dir = resolve_state_dir(
            self.project_root,
            state_dir=state_dir,
            local_mode=local_mode,
        )
        self.handoffs_rel = handoffs_rel
        self.local_mode = local_mode
        self.share_handoffs = False
        self.writer = writer or SafeFileWriter(
            self.project_root,
            state_dir=self.state_dir,
            local_mode=local_mode,
        )

    def set_share_handoffs(self, share: bool) -> None:
        self.share_handoffs = share

    def _write_rendered(self, handoff: Handoff, expected: FileSnapshot) -> None:
        with self.writer.lock("write"):
            if not self.local_mode:
                self.writer.sync_ignore_file(
                    self.handoffs_rel.rstrip("/\\"),
                    HANDOFFS_IGNORE_CONTENT,
                    share=self.share_handoffs,
                    lock_held=True,
                )
            self.writer.write_text(
                self._relative_file_path(handoff.handoff_id),
                render_handoff_markdown(handoff),
                expected_snapshot=expected,
                local_state=self.local_mode,
                lock_held=True,
            )

    def _base_dir(self) -> Path:
        return self.state_dir if self.local_mode else self.project_root

    def _handoffs_dir(self) -> Path:
        return resolve_project_path(
            self._base_dir(),
            self.handoffs_rel,
            allow_git_dir=self.local_mode,
            check_target_symlink=True,
        )

    def _relative_file_path(self, handoff_id: str) -> str:
        hid = validate_handoff_id(handoff_id)
        prefix = self.handoffs_rel.rstrip("/\\")
        return f"{prefix}/{hid}.md"

    def _handoff_file(self, handoff_id: str) -> Path:
        rel = self._relative_file_path(handoff_id)
        return resolve_project_path(
            self._base_dir(),
            rel,
            allow_git_dir=self.local_mode,
            check_target_symlink=True,
        )

    def _iter_handoff_files(self) -> list[Path]:
        folder = self._handoffs_dir()
        if inspect_link_state(folder):
            raise SymlinkRefusedError(f"Refused symlink handoffs directory: {folder}")
        if not folder.exists():
            return []
        try:
            st = folder.lstat()
        except OSError as exc:
            raise HandoffError(f"Could not inspect handoffs directory: {exc}") from exc
        if not stat.S_ISDIR(st.st_mode):
            raise NonRegularFileError(f"Handoffs path is not a directory: {folder}")
        try:
            entries = list(folder.iterdir())
        except OSError as exc:
            raise HandoffError(f"Could not list handoffs directory: {exc}") from exc
        files = [p for p in entries if p.suffix == ".md" and HANDOFF_ID_RE.fullmatch(p.stem)]
        files.sort(key=lambda p: p.stem, reverse=True)
        return files

    def write(self, handoff: Handoff) -> Handoff:
        clean = validate_handoff(handoff)
        self._write_rendered(clean, FileSnapshot(exists=False))
        return clean

    def read(self, handoff_id: str) -> Handoff:
        hid = validate_handoff_id(handoff_id)
        target = self._handoff_file(hid)
        if not target.exists():
            raise HandoffNotFoundError(f"Handoff not found: {hid}")
        return parse_handoff_markdown(_read_full_text(target), expected_id=hid)

    def list_summaries(
        self,
        *,
        status: str | None = None,
        to_actor: str | None = None,
        limit: int = 20,
    ) -> tuple[HandoffSummary, ...]:
        if limit < 1:
            raise HandoffError("`limit` must be at least 1.")
        want_status = validate_handoff_status(status) if status is not None else None
        want_to = to_actor.strip() if to_actor is not None else None
        out: list[HandoffSummary] = []
        for path in self._iter_handoff_files():
            summary = parse_handoff_summary(_read_header_block(path), expected_id=path.stem)
            if want_status is not None and summary.status != want_status:
                continue
            if want_to is not None and summary.to_actor != want_to:
                continue
            out.append(summary)
            if len(out) >= limit:
                break
        return tuple(out)

    def latest(
        self,
        *,
        to_actor: str | None = None,
        status: str | None = None,
    ) -> Handoff | None:
        matches = self.list_summaries(status=status, to_actor=to_actor, limit=1)
        if not matches:
            return None
        return self.read(matches[0].handoff_id)

    def count_open(self) -> int:
        count = 0
        for path in self._iter_handoff_files():
            summary = parse_handoff_summary(_read_header_block(path), expected_id=path.stem)
            if summary.status == "open":
                count += 1
        return count

    def update_status(self, handoff_id: str, status: str) -> Handoff:
        hid = validate_handoff_id(handoff_id)
        new_status = validate_handoff_status(status)
        target = self._handoff_file(hid)
        snap = snapshot_file(target)
        if not snap.exists:
            raise HandoffNotFoundError(f"Handoff not found: {hid}")
        existing = parse_handoff_markdown(_read_full_text(target), expected_id=hid)
        updated = Handoff(
            handoff_id=existing.handoff_id,
            created_at=existing.created_at,
            from_actor=existing.from_actor,
            to_actor=existing.to_actor,
            status=new_status,
            summary=existing.summary,
            next_steps=existing.next_steps,
            refs=existing.refs,
            branch=existing.branch,
            head_commit=existing.head_commit,
            notes=existing.notes,
        )
        self._write_rendered(updated, snap)
        return updated


register_storage_backend("markdown", MarkdownHandoffStorage)
