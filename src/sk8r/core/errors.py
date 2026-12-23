"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-21
Docs: src/sk8r/docs/code/core/errors.md
"""

from __future__ import annotations


class Sk8rError(Exception):
    def __init__(
        self,
        message: str,
        *,
        message_id: str | None = None,
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.message_id = message_id
        self.details = details or {}


class UnsafePathError(Sk8rError):
    pass


class SymlinkRefusedError(UnsafePathError):
    pass


class NonRegularFileError(Sk8rError):
    pass


class BackupError(Sk8rError):
    pass


class BackupVerificationError(BackupError):
    pass


class ConcurrentChangeError(Sk8rError):
    pass


class LockBusyError(Sk8rError):
    pass


class SettingsError(Sk8rError):
    def __init__(
        self,
        message: str,
        *,
        problems: list[str] | None = None,
        message_id: str | None = None,
    ) -> None:
        super().__init__(message, message_id=message_id)
        self.problems = list(problems or [message])


class SafetyLooseningError(SettingsError):
    pass


class GitError(Sk8rError):
    pass


class GitOperationForbiddenError(GitError):
    pass


class NotAGitRepositoryError(GitError):
    pass


class RecordsError(Sk8rError):
    pass


class UndoError(Sk8rError):
    pass


class SetupError(Sk8rError):
    pass


class SetupDriftError(SetupError):
    pass


class ConfirmationRequiredError(Sk8rError):
    pass


class ExtensionError(Sk8rError):
    pass


class HandoffError(Sk8rError):
    pass


class HandoffNotFoundError(HandoffError):
    pass


class WorkspaceError(Sk8rError):
    pass
