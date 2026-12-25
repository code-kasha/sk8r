"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-21
Docs: src/sk8r/docs/INDEX.md
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sk8r.core.connection import (
        EXTENSION_API_VERSION,
        VALID_MOMENTS,
        CheckSpec,
        CommandSpec,
        CoreConnection,
        Extension,
        ExtensionFailure,
        GuideTopic,
        MomentDecision,
        MomentSpec,
    )
    from sk8r.core.doctor import (
        VALID_DOCTOR_GROUPS,
        VALID_HOOK_STATES,
        Doctor,
        DoctorFinding,
        DoctorReport,
        HookSpec,
        HookStatus,
    )
    from sk8r.core.git import CommitInfo, CoreGit, RepoInfo, RepoStatus, StatusEntry
    from sk8r.core.messages import MessageCatalogue
    from sk8r.core.project import Project
    from sk8r.core.records import (
        LogEntry,
        PulseState,
        PulseWarning,
        RecordsStore,
        sanitize_display_text,
    )
    from sk8r.core.safewrite import (
        FileSnapshot,
        SafeFileWriter,
        WorkspaceLock,
        WriteReceipt,
        snapshot_file,
    )
    from sk8r.core.settings import LoadedSettings, ResolvedSetting, SettingSpec, SettingsStore
    from sk8r.core.setup import (
        PlannedAction,
        SetupContext,
        SetupEngine,
        SetupPlan,
        SetupResult,
        SetupStep,
        SetupStepFailure,
    )
    from sk8r.core.undo import (
        DamagedRecord,
        UndoOutcome,
        UndoPlan,
        UndoPlanItem,
        UndoRecord,
        UndoResult,
        UndoStore,
    )

_EXPORTS: dict[str, str] = {
    "EXTENSION_API_VERSION": "sk8r.core.connection",
    "VALID_MOMENTS": "sk8r.core.connection",
    "CheckSpec": "sk8r.core.connection",
    "CommandSpec": "sk8r.core.connection",
    "CoreConnection": "sk8r.core.connection",
    "Extension": "sk8r.core.connection",
    "ExtensionFailure": "sk8r.core.connection",
    "GuideTopic": "sk8r.core.connection",
    "MomentDecision": "sk8r.core.connection",
    "MomentSpec": "sk8r.core.connection",
    "VALID_DOCTOR_GROUPS": "sk8r.core.doctor",
    "VALID_HOOK_STATES": "sk8r.core.doctor",
    "Doctor": "sk8r.core.doctor",
    "DoctorFinding": "sk8r.core.doctor",
    "DoctorReport": "sk8r.core.doctor",
    "HookSpec": "sk8r.core.doctor",
    "HookStatus": "sk8r.core.doctor",
    "CommitInfo": "sk8r.core.git",
    "CoreGit": "sk8r.core.git",
    "RepoInfo": "sk8r.core.git",
    "RepoStatus": "sk8r.core.git",
    "StatusEntry": "sk8r.core.git",
    "MessageCatalogue": "sk8r.core.messages",
    "Project": "sk8r.core.project",
    "LogEntry": "sk8r.core.records",
    "PulseState": "sk8r.core.records",
    "PulseWarning": "sk8r.core.records",
    "RecordsStore": "sk8r.core.records",
    "sanitize_display_text": "sk8r.core.records",
    "FileSnapshot": "sk8r.core.safewrite",
    "SafeFileWriter": "sk8r.core.safewrite",
    "WorkspaceLock": "sk8r.core.safewrite",
    "WriteReceipt": "sk8r.core.safewrite",
    "snapshot_file": "sk8r.core.safewrite",
    "LoadedSettings": "sk8r.core.settings",
    "ResolvedSetting": "sk8r.core.settings",
    "SettingSpec": "sk8r.core.settings",
    "SettingsStore": "sk8r.core.settings",
    "PlannedAction": "sk8r.core.setup",
    "SetupContext": "sk8r.core.setup",
    "SetupEngine": "sk8r.core.setup",
    "SetupPlan": "sk8r.core.setup",
    "SetupResult": "sk8r.core.setup",
    "SetupStep": "sk8r.core.setup",
    "SetupStepFailure": "sk8r.core.setup",
    "DamagedRecord": "sk8r.core.undo",
    "UndoOutcome": "sk8r.core.undo",
    "UndoPlan": "sk8r.core.undo",
    "UndoPlanItem": "sk8r.core.undo",
    "UndoRecord": "sk8r.core.undo",
    "UndoResult": "sk8r.core.undo",
    "UndoStore": "sk8r.core.undo",
}

__all__ = [
    "EXTENSION_API_VERSION",
    "VALID_DOCTOR_GROUPS",
    "VALID_HOOK_STATES",
    "VALID_MOMENTS",
    "CheckSpec",
    "CommandSpec",
    "CommitInfo",
    "CoreConnection",
    "CoreGit",
    "DamagedRecord",
    "Doctor",
    "DoctorFinding",
    "DoctorReport",
    "Extension",
    "ExtensionFailure",
    "FileSnapshot",
    "GuideTopic",
    "HookSpec",
    "HookStatus",
    "LoadedSettings",
    "LogEntry",
    "MessageCatalogue",
    "MomentDecision",
    "MomentSpec",
    "PlannedAction",
    "Project",
    "PulseState",
    "PulseWarning",
    "RecordsStore",
    "RepoInfo",
    "RepoStatus",
    "ResolvedSetting",
    "SafeFileWriter",
    "SettingSpec",
    "SettingsStore",
    "SetupContext",
    "SetupEngine",
    "SetupPlan",
    "SetupResult",
    "SetupStep",
    "SetupStepFailure",
    "StatusEntry",
    "UndoOutcome",
    "UndoPlan",
    "UndoPlanItem",
    "UndoRecord",
    "UndoResult",
    "UndoStore",
    "WorkspaceLock",
    "WriteReceipt",
    "sanitize_display_text",
    "snapshot_file",
]


def __getattr__(name: str) -> object:
    if (module_name := _EXPORTS.get(name)) is not None:
        value = getattr(import_module(module_name), name)
        globals()[name] = value
        return value
    raise AttributeError(f"module 'sk8r.core' has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
