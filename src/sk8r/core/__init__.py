"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-21
Docs: src/sk8r/docs/INDEX.md
"""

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
