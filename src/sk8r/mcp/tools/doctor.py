"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra
Date: 2026-12-26
Docs: src/sk8r/docs/code/mcp.md
"""

from __future__ import annotations

from typing import Any

from sk8r.context import (
    DEFAULT_MAX_LINE_CHARS,
    MAX_IDENTIFIER_CHARS,
    MAX_LINE_CHARS,
    MAX_SECTION_LIMIT,
    MIN_LINE_CHARS,
    ContextOmission,
    bound_identifier,
    clip_text,
    scrub_paths,
)
from sk8r.core.doctor.models import DoctorFinding
from sk8r.core.doctor.private_names import PrivacyRules, is_private_project_path, privacy_rules
from sk8r.core.errors import Sk8rError, UnsafePathError
from sk8r.core.paths import validate_relative_path
from sk8r.core.project import Project
from sk8r.core.records.models import sanitize_display_text
from sk8r.mcp.protocol import ToolResult, read_opt_bool, read_opt_int, reject_unknown_keys
from sk8r.mcp.read_helpers import (
    DEFAULT_DOCTOR_LIMIT,
    MCP_SCHEMA_VERSION,
    REDACTED_FINDING_SUMMARIES,
    omissions_to_list,
    resolve_record_paths,
)

_DOCTOR_KEYS = frozenset({"quick", "limit", "max_line_chars"})


def redact_doctor_finding(
    project: Project,
    finding: DoctorFinding,
    *,
    max_line_chars: int,
    rules: PrivacyRules,
) -> tuple[dict[str, Any], bool, bool, bool]:
    code = sanitize_display_text(finding.code)
    title = scrub_paths(
        finding.title,
        project_root=project.project_root,
        state_dir=project.state_dir,
        max_chars=max_line_chars,
    )
    title_clipped = title.endswith("...") and not finding.title.rstrip().endswith("...")
    if code in REDACTED_FINDING_SUMMARIES or code.startswith("private."):
        raw_summary = REDACTED_FINDING_SUMMARIES.get(
            code,
            "Health finding references a private path (redacted; run `sk8r doctor` locally).",
        )
        summary, sum_clipped = clip_text(raw_summary, max_line_chars)
        return (
            {
                "code": code,
                "group": finding.group,
                "title": title,
                "summary": summary,
                "path": None,
                "fix_hint": None,
            },
            True,
            title_clipped or sum_clipped,
            False,
        )

    safe_path: str | None = None
    path_omitted = False
    if finding.path:
        try:
            rel_path = validate_relative_path(finding.path, allow_git_dir=False)
        except UnsafePathError:
            raw_summary = "Health finding references a private or external path (redacted; run `sk8r doctor` locally)."
            summary, sum_clipped = clip_text(raw_summary, max_line_chars)
            return (
                {
                    "code": code,
                    "group": finding.group,
                    "title": title,
                    "summary": summary,
                    "path": None,
                    "fix_hint": None,
                },
                True,
                title_clipped or sum_clipped,
                False,
            )
        if is_private_project_path(project.project_root, rel_path, rules=rules, allow_git_dir=False):
            raw_summary = "Health finding references a private path (redacted; run `sk8r doctor` locally)."
            summary, sum_clipped = clip_text(raw_summary, max_line_chars)
            return (
                {
                    "code": code,
                    "group": finding.group,
                    "title": title,
                    "summary": summary,
                    "path": None,
                    "fix_hint": None,
                },
                True,
                title_clipped or sum_clipped,
                False,
            )
        safe_path, path_omitted = bound_identifier(rel_path, MAX_IDENTIFIER_CHARS)

    summary = scrub_paths(
        finding.summary,
        project_root=project.project_root,
        state_dir=project.state_dir,
        max_chars=max_line_chars,
    )
    sum_clipped = summary.endswith("...") and not finding.summary.rstrip().endswith("...")
    fix_hint: str | None = None
    hint_clipped = False
    if finding.fix_hint:
        fix_hint = scrub_paths(
            finding.fix_hint,
            project_root=project.project_root,
            state_dir=project.state_dir,
            max_chars=max_line_chars,
        )
        hint_clipped = fix_hint.endswith("...") and not finding.fix_hint.rstrip().endswith("...")
    return (
        {
            "code": code,
            "group": finding.group,
            "title": title,
            "summary": summary,
            "path": safe_path,
            "fix_hint": fix_hint,
        },
        False,
        title_clipped or sum_clipped or hint_clipped,
        path_omitted,
    )


def run_sk8r_doctor(project: Project, arguments: dict[str, Any]) -> ToolResult:
    reject_unknown_keys(arguments, _DOCTOR_KEYS, "sk8r_doctor")
    quick = read_opt_bool(arguments, "quick", default=True)
    limit = read_opt_int(
        arguments, "limit", default=DEFAULT_DOCTOR_LIMIT, minimum=0, maximum=MAX_SECTION_LIMIT
    )
    max_line_chars = read_opt_int(
        arguments,
        "max_line_chars",
        default=DEFAULT_MAX_LINE_CHARS,
        minimum=MIN_LINE_CHARS,
        maximum=MAX_LINE_CHARS,
    )

    resolve_record_paths(project, max_line_chars)
    health_rules = privacy_rules(
        project.project_root,
        project.state_dir,
        allow_shared_patterns=(),
        share_handoffs=False,
    )
    omissions: list[ContextOmission] = []
    try:
        report = project.doctor.run(quick=quick)
    except (Sk8rError, OSError) as exc:
        detail = scrub_paths(
            str(exc),
            project_root=project.project_root,
            state_dir=project.state_dir,
            max_chars=max_line_chars,
        )
        omissions.append(ContextOmission("health", "error", detail))
        return ToolResult(
            payload={
                "schema_version": MCP_SCHEMA_VERSION,
                "available": False,
                "quick": quick,
                "is_healthy": None,
                "broken_count": None,
                "tidy_count": None,
                "omitted_count": None,
                "checks_run": [],
                "findings": [],
                "truncated": False,
                "omissions": omissions_to_list(omissions),
            }
        )

    ordered = (*report.broken, *report.tidy)
    findings: list[dict[str, Any]] = []
    any_redacted = any_clipped = any_path_omitted = False
    for item in ordered[:limit]:
        brief, redacted, clipped, path_omitted = redact_doctor_finding(
            project, item, max_line_chars=max_line_chars, rules=health_rules
        )
        any_redacted = any_redacted or redacted
        any_clipped = any_clipped or clipped
        any_path_omitted = any_path_omitted or path_omitted
        findings.append(brief)

    omitted_count = max(0, len(ordered) - len(findings))
    if any_redacted:
        omissions.append(ContextOmission("health", "redacted", "Private or external paths redacted from health findings."))
    if omitted_count > 0:
        omissions.append(
            ContextOmission("health", "truncated", f"Showing {len(findings)} of {len(ordered)} health findings.", omitted_count=omitted_count)
        )
    if any_clipped:
        omissions.append(ContextOmission("health", "truncated", f"Health finding text clipped to {max_line_chars} characters."))
    if any_path_omitted:
        omissions.append(ContextOmission("health", "truncated", f"Oversized health finding paths omitted (>{MAX_IDENTIFIER_CHARS} chars)."))

    return ToolResult(
        payload={
            "schema_version": MCP_SCHEMA_VERSION,
            "available": True,
            "quick": report.quick,
            "is_healthy": report.is_healthy,
            "broken_count": len(report.broken),
            "tidy_count": len(report.tidy),
            "omitted_count": omitted_count,
            "checks_run": list(report.checks_run),
            "findings": findings,
            "truncated": any(item.reason == "truncated" for item in omissions),
            "omissions": omissions_to_list(omissions),
        }
    )
