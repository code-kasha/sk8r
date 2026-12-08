"""Immutable launch plans with separate checks for required paths and safe folders."""

import json
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from sk8r.config import Commands, Config
from sk8r.paths import PathError, resolve_inside
from sk8r.programs import PYTHON_MISSING, program_name, python_install_hint


class PlanError(ValueError):
    """A requested plan cannot be prepared."""


@dataclass(frozen=True)
class PlannedTab:
    """One terminal tab of a launch plan: its title, folder and commands in order."""

    title: str
    relative_dir: PurePosixPath
    folder: Path
    commands: Commands


@dataclass(frozen=True)
class LaunchPlan:
    """A profile, with an optional variant applied, as the tabs to start."""

    profile: str
    variant: str | None
    tabs: tuple[PlannedTab, ...]


def build_plan(config: Config, profile: str, variant: str | None = None) -> LaunchPlan:
    """Assemble validated settings and select the available name for bare Python."""
    if profile not in config.run:
        raise PlanError(f"unknown profile {profile!r}; available profiles: {', '.join(config.run) or 'none'}")
    selected = config.run[profile]
    if variant is not None and variant not in selected.variants:
        raise PlanError(
            f"unknown variant {variant!r} for {profile!r}; available variants: {', '.join(selected.variants) or 'none'}"
        )
    replacements = selected.variants[variant].replace if variant is not None else {}
    root = config.source.parent
    return LaunchPlan(
        profile,
        variant,
        tuple(
            PlannedTab(
                tab.title,
                tab.dir,
                root.joinpath(*tab.dir.parts),
                tuple(
                    (program_name(root.joinpath(*tab.dir.parts), command[0]), *command[1:])
                    for command in replacements.get(tab.title, tab.commands)
                ),
            )
            for tab in selected.tabs
        ),
    )


def prepare_plan(config: Config, profile: str, variant: str | None = None) -> LaunchPlan:
    """Check requirements and resolve safe folders before returning any plan."""
    plan = build_plan(config, profile, variant)
    selected = config.run[profile]
    root = config.source.parent

    def resolve(path: PurePosixPath, label: str) -> Path:
        try:
            return resolve_inside(root, path)
        except PathError as exc:
            raise PathError(f"{label}: {exc}") from exc

    missing = [
        str(path)
        for path in selected.requires
        if not resolve(path, f"profile {profile!r} requires {str(path)!r}").exists()
    ]
    if missing:
        raise PlanError(
            f"profile {profile!r} requires missing paths: {', '.join(missing)}"
            + (f"\n{selected.hint}" if selected.hint else "")
        )
    tabs = []
    invalid = []
    for tab in plan.tabs:
        label = f"tab {tab.title!r} dir {str(tab.relative_dir)!r}"
        folder = resolve(tab.relative_dir, label)
        if not folder.is_dir():
            invalid.append(label)
        tabs.append(PlannedTab(tab.title, tab.relative_dir, folder, tab.commands))
    if invalid:
        raise PlanError("tab folders missing or not directories: " + "; ".join(invalid))
    return LaunchPlan(plan.profile, plan.variant, tuple(tabs))


def describe_plan(plan: LaunchPlan, root: Path | None = None) -> str:
    """Describe a plan as text: each tab with its folder and its commands as JSON argument lists.

    With the repository ``root``, each command also names the program that would run, so what
    is shown is what runs.
    """
    lines = [f"profile: {plan.profile}", f"variant: {plan.variant or '(default)'}"]
    for tab in plan.tabs:
        lines.extend((f"tab: {tab.title}", f"  dir: {tab.relative_dir}", f"  folder: {tab.folder}"))
        for i, command in enumerate(tab.commands, 1):
            lines.append(f"  command {i}: {json.dumps(command)}")
            if root is not None:
                lines.append(f"    program: {describe_program(root, tab.folder, command[0])}")
    return "\n".join(lines)


def describe_program(root: Path, folder: Path, program: str) -> str:
    """The absolute path a command's program resolves to, or why it does not resolve."""
    from sk8r.doctor import resolve_program

    try:
        found = resolve_program(root, folder, program)
    except (OSError, ValueError):
        found = None
    if found is not None:
        return str(found)
    hint = python_install_hint(program)
    return f"{PYTHON_MISSING}. {hint}" if hint else "not found"


def describe_profiles(config: Config) -> str:
    """List the repository's run profiles and their variants with descriptions."""
    lines = ["run profiles:"]
    for profile in config.run.values():
        lines.append(f"  {profile.name}{': ' + profile.description if profile.description else ''}")
        for variant in profile.variants.values():
            lines.append(f"    {variant.name}{': ' + variant.description if variant.description else ''}")
    return "\n".join(lines) if config.run else "run profiles: none"


def select_tab(plan: LaunchPlan, ref: str) -> PlannedTab:
    """Select a one-based number or an exact title."""
    if ref.isascii() and ref.isdigit() and 1 <= int(ref) <= len(plan.tabs):
        return plan.tabs[int(ref) - 1]
    for tab in plan.tabs:
        if tab.title == ref:
            return tab
    raise PlanError(f"unknown tab {ref!r}; use a title or a 1-based tab number")


def run_here(config: Config, tab: PlannedTab) -> int:
    """Run commands with inherited stdio and foreground signal delivery."""
    import subprocess

    from sk8r.doctor import resolve_program

    try:
        for command in tab.commands:
            folder = resolve_inside(config.source.parent, tab.relative_dir)
            program = resolve_program(config.source.parent, folder, command[0])
            if program is None:
                raise PlanError(f"program unavailable: {command[0]}")
            if program.suffix.lower() in (".cmd", ".bat") and any('"' in arg or "%" in arg for arg in command[1:]):
                raise PlanError('batch program arguments cannot contain quotes (") or %')
            sys.stdout.flush()
            sys.stderr.flush()
            result = subprocess.run([str(program), *command[1:]], cwd=folder, check=False)
            if result.returncode:
                return result.returncode if result.returncode > 0 else 128 - result.returncode
    except KeyboardInterrupt:
        return 130
    return 0


def start_findings(config: Config, plan: LaunchPlan):
    """Add tab-specific setup blocks to the ordinary read-only checks."""
    from sk8r.doctor import Finding, Fix, profile_findings
    from sk8r.setup_records import needed

    findings = profile_findings(config, plan.profile, plan.variant, tab_titles={t.title for t in plan.tabs})
    findings = [
        Finding(f.code, "block", f.subject, f.message, f.fix) if f.code == "env-missing" else f for f in findings
    ]
    for index, entry in enumerate(config.run[plan.profile].setup):
        reason = needed(config.source.parent, plan.profile, index, entry)
        tabs = [t.title for t in plan.tabs if t.relative_dir.is_relative_to(entry.dir)]
        if reason and tabs:
            findings.append(
                Finding(
                    "setup-needed",
                    "block",
                    "profile:" + plan.profile,
                    f"{', '.join(tabs)}: {reason}; use setup button {plan.profile + ' setup'!r} ({entry.description}) and sk8r setup {plan.profile}.",
                    Fix(
                        "Complete approved setup before launching.",
                        ("sk8r", "setup", plan.profile),
                        str(config.source.parent),
                    ),
                )
            )
    return findings
