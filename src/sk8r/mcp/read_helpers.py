"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra
Date: 2026-12-26
Docs: src/sk8r/docs/code/mcp.md
"""

from __future__ import annotations

import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sk8r.context.models import (
    MAX_IDENTIFIER_CHARS,
    ContextOmission,
    bound_identifier,
    clip_text,
    scrub_paths,
)
from sk8r.core.doctor.private_names import PrivacyRules, is_private_project_path, privacy_rules
from sk8r.core.errors import Sk8rError
from sk8r.core.paths import resolve_project_path
from sk8r.core.project import Project
from sk8r.core.setup import has_saved_local_setup

MCP_SCHEMA_VERSION = 1
DEFAULT_PLAN_TASK_LIMIT = 20
DEFAULT_LOG_TOOL_LIMIT = 20
DEFAULT_DOCTOR_LIMIT = 20
DEFAULT_DOC_MAX_CHARS = 16000
MIN_DOC_MAX_CHARS = 200
MAX_DOC_MAX_CHARS = 32768
MAX_HANDOFF_NOTES_CHARS = 4000
REDACTED_PATH = "[redacted]"
OMITTED_PATH = "[omitted]"

REDACTED_FINDING_SUMMARIES = {
    "private.staged": "Private file staged for commit (path redacted; run `sk8r doctor --quick` locally).",
    "private.unignored": "Unignored private files detected (paths redacted; run `sk8r doctor --quick` locally).",
    "private.tracked": "Private file tracked in Git (path redacted; run `sk8r doctor` locally).",
    "private.history": "Private files present in Git history (paths redacted; run `sk8r doctor` locally).",
    "records.private_path": "Private-looking path configured for project records (redacted; run `sk8r doctor --quick` locally).",
    "config.invalid": "Invalid `sk8r.toml` configuration (details omitted; run `sk8r doctor --quick` locally).",
    "config.symlink": "Configuration file `sk8r.toml` is a symlink (run `sk8r doctor --quick` locally).",
    "undo.unresolved_recovery": "Unresolved recovery marker detected (details redacted; run `sk8r doctor --quick` locally).",
}


@dataclass(frozen=True)
class RecordPaths:
    plan_rel: str
    log_rel: str
    handoffs_rel: str
    share_handoffs: bool
    record_rules: PrivacyRules
    handoff_rules: PrivacyRules
    omissions: tuple[ContextOmission, ...]


def record_privacy_rules(project: Project, *, share_handoffs: bool) -> PrivacyRules:
    if project.local_mode:
        return PrivacyRules(share_handoffs=share_handoffs)
    return privacy_rules(project.project_root, project.state_dir, share_handoffs=share_handoffs)


def resolve_record_paths(project: Project, max_line_chars: int) -> RecordPaths:
    if not project.local_mode:
        try:
            saved_local = has_saved_local_setup(project.project_root, project.state_dir)
        except Sk8rError:
            saved_local = False
        if saved_local:
            raise ValueError(
                "Project has a saved local setup; open it with Project.open(...) or Project(..., local_mode=True)."
            )

    omissions: list[ContextOmission] = []
    loaded, _mode, findings = project.inspect_settings()
    missing_cfg = any(item.code == "config.missing" for item in findings)
    error_finding = next((item for item in findings if item.code != "config.missing"), None)
    if missing_cfg:
        omissions.append(
            ContextOmission("project", "missing", "No sk8r.toml found; using default project settings.")
        )
    if error_finding is not None:
        safe_msg = REDACTED_FINDING_SUMMARIES.get(
            error_finding.code,
            "Configuration could not be loaded; using default project settings. Run `sk8r doctor --quick` locally.",
        )
        omissions.append(
            ContextOmission("project", "error", clip_text(safe_msg, max_line_chars)[0])
        )

    plan_rel = str(loaded.get("project", "plan")) if loaded is not None else "TODO.md"
    log_rel = str(loaded.get("project", "log")) if loaded is not None else "log.md"
    handoffs_rel = str(loaded.get("project", "handoffs")) if loaded is not None else ".sk8r/handoffs"
    share_handoffs = bool(loaded.get("project", "share_handoffs")) if loaded is not None else False
    return RecordPaths(
        plan_rel=plan_rel,
        log_rel=log_rel,
        handoffs_rel=handoffs_rel,
        share_handoffs=share_handoffs,
        record_rules=record_privacy_rules(project, share_handoffs=False),
        handoff_rules=record_privacy_rules(project, share_handoffs=True),
        omissions=tuple(omissions),
    )


def display_record_path(
    project: Project,
    rel_path: str,
    rules: PrivacyRules,
) -> tuple[str, bool]:
    base = project.state_dir if project.local_mode else project.project_root
    if is_private_project_path(base, rel_path, rules=rules, allow_git_dir=project.local_mode):
        return REDACTED_PATH, False
    bounded, omitted = bound_identifier(rel_path, MAX_IDENTIFIER_CHARS)
    if omitted or bounded is None:
        return OMITTED_PATH, True
    return bounded, False


def resolve_readable_file(
    project: Project,
    rel_path: str,
    *,
    section: str,
    rules: PrivacyRules,
    max_line_chars: int,
    omissions: list[ContextOmission],
) -> tuple[Path | None, str]:
    base = project.state_dir if project.local_mode else project.project_root
    if is_private_project_path(base, rel_path, rules=rules, allow_git_dir=project.local_mode):
        omissions.append(
            ContextOmission(
                section,
                "redacted",
                f"Refused to read private-looking path configured for {section}.",
            )
        )
        return None, "redacted"
    try:
        target = resolve_project_path(
            base,
            rel_path,
            allow_git_dir=project.local_mode,
            check_target_symlink=True,
        )
    except Sk8rError as exc:
        detail = scrub_paths(
            str(exc),
            project_root=project.project_root,
            state_dir=project.state_dir,
            max_chars=max_line_chars,
        )
        omissions.append(ContextOmission(section, "error", detail))
        return None, "error"
    try:
        if not target.exists():
            bounded, omitted = bound_identifier(rel_path, MAX_IDENTIFIER_CHARS)
            label = f"`{bounded}`" if (bounded is not None and not omitted) else f"configured {section} path"
            omissions.append(
                ContextOmission(section, "missing", clip_text(f"{label} does not exist yet.", max_line_chars)[0])
            )
            return None, "missing"
        st = target.lstat()
    except (Sk8rError, OSError) as exc:
        detail = scrub_paths(
            str(exc),
            project_root=project.project_root,
            state_dir=project.state_dir,
            max_chars=max_line_chars,
        )
        omissions.append(ContextOmission(section, "error", detail))
        return None, "error"
    if not stat.S_ISREG(st.st_mode):
        omissions.append(ContextOmission(section, "error", f"Configured {section} path is not a regular file."))
        return None, "error"
    return target, "ok"


def omissions_to_list(omissions: list[ContextOmission]) -> list[dict[str, Any]]:
    return [
        {
            "section": item.section,
            "reason": item.reason,
            "detail": item.detail,
            "omitted_count": item.omitted_count,
        }
        for item in omissions
    ]
