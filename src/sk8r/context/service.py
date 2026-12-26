"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Helium (High), Claude Opus 5.6, GPT-6.3 Astra, Hy4 flash Free (via OpenCode)
Date: 2026-12-26
Docs: src/sk8r/docs/code/context.md
"""

from __future__ import annotations

from sk8r.context.handoffs import collect_handoffs
from sk8r.context.models import (
    CONTEXT_SCHEMA_VERSION,
    MAX_IDENTIFIER_CHARS,
    ContextOmission,
    ContextOptions,
    GitBrief,
    HealthBrief,
    HealthFindingBrief,
    ProjectContext,
    ProjectIdentity,
    bound_identifier,
    clip_text,
    scrub_paths,
    validate_context_options,
)
from sk8r.context.records import collect_log, collect_pulse
from sk8r.context.team import collect_team
from sk8r.core.doctor.models import DoctorFinding
from sk8r.core.doctor.private_names import PrivacyRules, is_private_project_path, privacy_rules
from sk8r.core.errors import GitError, NotAGitRepositoryError, Sk8rError, UnsafePathError
from sk8r.core.paths import validate_relative_path
from sk8r.core.project import Project
from sk8r.core.records.models import sanitize_display_text
from sk8r.core.setup import has_saved_local_setup

_REDACTED_PATH = "[redacted]"
_OMITTED_PATH = "[omitted]"
_REDACTED_SUMMARIES = {
    "private.staged": "Private file staged for commit (path redacted; run `sk8r doctor --quick` locally).",
    "private.unignored": "Unignored private files detected (paths redacted; run `sk8r doctor --quick` locally).",
    "private.tracked": "Private file tracked in Git (path redacted; run `sk8r doctor --quick` locally).",
    "private.history": "Private files present in Git history (paths redacted; run `sk8r doctor --quick` locally).",
    "records.private_path": "Private-looking path configured for project records (redacted; run `sk8r doctor --quick` locally).",
    "config.invalid": "Invalid `sk8r.toml` configuration (details omitted; run `sk8r doctor --quick` locally).",
    "config.symlink": "Configuration file `sk8r.toml` is a symlink (run `sk8r doctor --quick` locally).",
    "undo.unresolved_recovery": "Unresolved recovery marker detected (details redacted; run `sk8r doctor --quick` locally).",
}


def _record_privacy_rules(project: Project, *, share_handoffs: bool) -> PrivacyRules:
    if project.local_mode:
        return PrivacyRules(share_handoffs=share_handoffs)
    return privacy_rules(project.project_root, project.state_dir, share_handoffs=share_handoffs)


def _display_record_path(
    project: Project,
    path: str,
    rules: PrivacyRules,
) -> tuple[str, bool]:
    base = project.state_dir if project.local_mode else project.project_root
    if is_private_project_path(base, path, rules=rules, allow_git_dir=project.local_mode):
        return _REDACTED_PATH, False
    bounded, omitted = bound_identifier(path, MAX_IDENTIFIER_CHARS)
    if omitted or bounded is None:
        return _OMITTED_PATH, True
    return bounded, False


def _scrub(project: Project, text: str, max_chars: int) -> str:
    return scrub_paths(text, project_root=project.project_root, state_dir=project.state_dir, max_chars=max_chars)


def _collect_identity(
    project: Project,
    options: ContextOptions,
    omissions: list[ContextOmission],
) -> tuple[ProjectIdentity, str, str, str]:
    if not project.local_mode:
        try:
            saved_local = has_saved_local_setup(project.project_root, project.state_dir)
        except Sk8rError:
            saved_local = False
        if saved_local:
            raise ValueError(
                "Project has a saved local setup; open it with Project.open(...) or Project(..., local_mode=True)."
            )

    effective_mode = "local" if project.local_mode else "project"
    raw_fallback_name = sanitize_display_text(project.project_root.name) or "project"
    loaded, _resolved_mode, findings = project.inspect_settings()
    missing_cfg = any(item.code == "config.missing" for item in findings)
    error_finding = next((item for item in findings if item.code != "config.missing"), None)

    if missing_cfg:
        omissions.append(
            ContextOmission("project", "missing", "No sk8r.toml found; using default project settings.")
        )
    if error_finding is not None:
        safe_msg = _REDACTED_SUMMARIES.get(
            error_finding.code,
            "Configuration could not be loaded; using default project settings. Run `sk8r doctor --quick` locally.",
        )
        omissions.append(ContextOmission("project", "error", clip_text(safe_msg, options.max_line_chars)[0]))

    if loaded is None:
        fallback_name, fallback_clipped = clip_text(raw_fallback_name, options.max_line_chars)
        if fallback_clipped:
            omissions.append(
                ContextOmission("project", "truncated", f"Project name clipped to {options.max_line_chars} characters.")
            )
        identity = ProjectIdentity(
            name=fallback_name, kind="code", mode=effective_mode, project_root=project.project_root,
            config_source="default", records_branch=None, plan_path="TODO.md",
            log_path="log.md", handoffs_path=".sk8r/handoffs", share_handoffs=False,
        )
        return identity, "TODO.md", "log.md", ".sk8r/handoffs"

    cfg_path = project.config_path()
    config_source = (
        "default"
        if missing_cfg
        else ("local" if (cfg_path is not None and cfg_path.parent == project.state_dir) else "project")
    )
    raw_name = (
        str(loaded.get("project", "name"))
        if loaded.source_of("project", "name") != "default"
        else raw_fallback_name
    )
    name, name_clipped = clip_text(raw_name, options.max_line_chars)
    raw_branch = str(loaded.get("project", "records_branch")).strip()
    records_branch: str | None = None
    id_omitted = False
    if raw_branch:
        records_branch, branch_omitted = bound_identifier(raw_branch, MAX_IDENTIFIER_CHARS)
        id_omitted = id_omitted or branch_omitted

    plan_rel, log_rel = str(loaded.get("project", "plan")), str(loaded.get("project", "log"))
    handoffs_rel = str(loaded.get("project", "handoffs"))
    share_handoffs = bool(loaded.get("project", "share_handoffs"))
    rec_rules = _record_privacy_rules(project, share_handoffs=False)
    handoff_rules = _record_privacy_rules(project, share_handoffs=True)
    plan_disp, p_om = _display_record_path(project, plan_rel, rec_rules)
    log_disp, l_om = _display_record_path(project, log_rel, rec_rules)
    handoff_disp, h_om = _display_record_path(project, handoffs_rel, handoff_rules)
    id_omitted = id_omitted or p_om or l_om or h_om

    if name_clipped:
        omissions.append(
            ContextOmission("project", "truncated", f"Project name clipped to {options.max_line_chars} characters.")
        )
    if id_omitted:
        omissions.append(
            ContextOmission("project", "truncated", f"Oversized project metadata omitted (>{MAX_IDENTIFIER_CHARS} chars).")
        )
    identity = ProjectIdentity(
        name=name, kind=str(loaded.get("project", "kind")), mode=effective_mode,
        project_root=project.project_root, config_source=config_source,
        records_branch=records_branch, plan_path=plan_disp,
        log_path=log_disp, handoffs_path=handoff_disp, share_handoffs=share_handoffs,
    )
    return identity, plan_rel, log_rel, handoffs_rel


def _collect_git(
    project: Project,
    options: ContextOptions,
    omissions: list[ContextOmission],
) -> GitBrief:
    try:
        repo = project.git(timeout_seconds=options.git_timeout_seconds)
        branch, head, status = repo.current_branch(), repo.head_commit(), repo.status()
    except NotAGitRepositoryError:
        omissions.append(ContextOmission("git", "unavailable", "Not a Git repository."))
        return GitBrief(available=False)
    except (GitError, OSError) as exc:
        msg = _scrub(project, str(exc), options.max_line_chars)
        omissions.append(ContextOmission("git", "error", msg))
        return GitBrief(available=False, error=msg)

    bounded_branch, branch_om = bound_identifier(branch, MAX_IDENTIFIER_CHARS) if branch else (None, False)
    bounded_head, head_om = bound_identifier(head, MAX_IDENTIFIER_CHARS) if head else (None, False)
    if branch_om or head_om:
        omissions.append(
            ContextOmission("git", "truncated", f"Oversized Git identifier omitted (>{MAX_IDENTIFIER_CHARS} chars).")
        )
    return GitBrief(
        available=True, branch=bounded_branch, head_commit=bounded_head, is_clean=status.is_clean,
        staged_count=len(status.staged), unstaged_count=len(status.unstaged),
        untracked_count=len(status.untracked), is_worktree=repo.info.is_worktree,
    )


def _brief_finding(
    project: Project,
    finding: DoctorFinding,
    max_line_chars: int,
    rules: PrivacyRules,
) -> tuple[HealthFindingBrief, bool, bool, bool]:
    code = sanitize_display_text(finding.code)
    if code in _REDACTED_SUMMARIES or code.startswith("private."):
        raw_summary = _REDACTED_SUMMARIES.get(
            code,
            "Health finding references a private path (redacted; run `sk8r doctor --quick` locally).",
        )
        summary, was_clipped = clip_text(raw_summary, max_line_chars)
        return HealthFindingBrief(code, finding.group, summary, None), True, was_clipped, False

    safe_path: str | None = None
    path_omitted = False
    if finding.path:
        try:
            rel_path = validate_relative_path(finding.path, allow_git_dir=False)
        except UnsafePathError:
            raw_summary = "Health finding references a private or external path (redacted; run `sk8r doctor --quick` locally)."
            summary, was_clipped = clip_text(raw_summary, max_line_chars)
            return HealthFindingBrief(code, finding.group, summary, None), True, was_clipped, False
        if is_private_project_path(project.project_root, rel_path, rules=rules, allow_git_dir=False):
            raw_summary = "Health finding references a private path (redacted; run `sk8r doctor --quick` locally)."
            summary, was_clipped = clip_text(raw_summary, max_line_chars)
            return HealthFindingBrief(code, finding.group, summary, None), True, was_clipped, False
        safe_path, path_omitted = bound_identifier(rel_path, MAX_IDENTIFIER_CHARS)

    scrubbed = _scrub(project, finding.summary, max_line_chars)
    was_clipped = scrubbed.endswith("...") and not finding.summary.rstrip().endswith("...")
    return HealthFindingBrief(code, finding.group, scrubbed, safe_path), False, was_clipped, path_omitted


def _collect_health(
    project: Project,
    options: ContextOptions,
    rules: PrivacyRules,
    omissions: list[ContextOmission],
) -> HealthBrief:
    if not options.include_health or options.health_limit == 0:
        omissions.append(ContextOmission("health", "disabled", "Lightweight health check skipped."))
        return HealthBrief(available=False, is_healthy=None)
    try:
        report = project.doctor.run(quick=True)
    except (Sk8rError, OSError) as exc:
        omissions.append(ContextOmission("health", "error", _scrub(project, str(exc), options.max_line_chars)))
        return HealthBrief(available=False, is_healthy=None)

    ordered = (*report.broken, *report.tidy)
    selected = ordered[: options.health_limit]
    findings: list[HealthFindingBrief] = []
    any_redacted = any_clipped = any_path_omitted = False
    for item in selected:
        brief, redacted, clipped, path_omitted = _brief_finding(project, item, options.max_line_chars, rules)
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
        omissions.append(
            ContextOmission("health", "truncated", f"Health finding summaries clipped to {options.max_line_chars} characters.")
        )
    if any_path_omitted:
        omissions.append(
            ContextOmission("health", "truncated", f"Oversized health finding paths omitted (>{MAX_IDENTIFIER_CHARS} chars).")
        )
    return HealthBrief(
        available=True, is_healthy=report.is_healthy, broken_count=len(report.broken),
        tidy_count=len(report.tidy), findings=tuple(findings), omitted_count=omitted_count,
        checks_run=report.checks_run,
    )


def build_project_context(
    project: Project,
    *,
    options: ContextOptions | None = None,
) -> ProjectContext:
    resolved_options = validate_context_options(options or ContextOptions())
    omissions: list[ContextOmission] = []
    identity, plan_rel, log_rel, handoffs_rel = _collect_identity(project, resolved_options, omissions)
    rec_rules = _record_privacy_rules(project, share_handoffs=False)
    handoff_rules = _record_privacy_rules(project, share_handoffs=True)
    health_rules = privacy_rules(project.project_root, project.state_dir, allow_shared_patterns=(), share_handoffs=False)
    git = _collect_git(project, resolved_options, omissions)
    pulse = collect_pulse(project, plan_rel, resolved_options, omissions, rules=rec_rules)
    log = collect_log(project, log_rel, resolved_options, omissions, rules=rec_rules)
    handoffs = collect_handoffs(project, handoffs_rel, identity.share_handoffs, resolved_options, omissions, rules=handoff_rules)
    team = collect_team(project, resolved_options, omissions, rules=rec_rules)
    health = _collect_health(project, resolved_options, health_rules, omissions)
    truncated = any(item.reason == "truncated" for item in omissions)
    return ProjectContext(
        schema_version=CONTEXT_SCHEMA_VERSION, project=identity, git=git, pulse=pulse,
        log=log, handoffs=handoffs, team=team, health=health, omissions=tuple(omissions), truncated=truncated,
    )
