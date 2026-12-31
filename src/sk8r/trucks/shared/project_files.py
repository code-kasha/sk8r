"""
Written by: Claude Opus 5.6, Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Grok 4.5, Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from sk8r.core.errors import Sk8rError
from sk8r.trucks.shared.base import BaseTruck
from sk8r.trucks.shared.installed_files import (
    CHANGED,
    MISSING,
    OUTDATED,
    READY,
    InstalledFile,
    read_installed,
)

if TYPE_CHECKING:
    from sk8r.core.connection.models import Extension
    from sk8r.core.setup.models import PlannedAction, SetupContext


def _legacy_template_notes(truck: BaseTruck) -> list[str]:
    notes = []
    for name, guidance in (
        ("missing_model", "Remove this hint. Guard uses the catalogue when model identity is missing."),
        ("failure_note", "Use `failure_reason()` for a safe failure message."),
        ("unsafe_target", "For a custom denial, raise `Blocked(..., message_id='guard.unsafe_target')`."),
    ):
        if any(name in vars(base) for base in type(truck).__mro__):
            notes.append(f"sk8r ignores the legacy `{name}` template. Remove it from the truck. {guidance}")
    return notes


class ProjectFiles(BaseTruck):
    """Setup, updates, repair and Doctor for the files your AI tool reads.

    List them in `files`: a `HookFile` or `SkillFile` belongs to sk8r, and a `SettingsFile` belongs
    to the person, so sk8r only adds its part.
    """

    files: ClassVar[tuple[InstalledFile, ...]]
    setup_id: ClassVar[str] = "setup"
    info: ClassVar[dict[str, object]] = {}
    _needs: ClassVar[dict[str, Any]] = {"files": InstalledFile}

    def find_problem(self, root: Path) -> dict[str, str] | None:
        """Look for other things that switch the guard off, such as a setting. See `broken()`."""
        return None

    def doctor_notes(self, root: Path) -> tuple[str, ...]:
        """Things the person should know that sk8r can't check itself."""
        return ()

    def broken(self, summary: str, path: str, fix_hint: str = "") -> dict[str, str]:
        """A Doctor finding: the guard doesn't work."""
        return self._finding("broken", summary, path, fix_hint)

    def tidy(self, summary: str, path: str, fix_hint: str = "") -> dict[str, str]:
        """A Doctor finding: something to clean up or update."""
        return self._finding("tidy", summary, path, fix_hint)

    def plan_setup(self, ctx: SetupContext) -> list[PlannedAction]:
        """What setup would write. Nothing is written here."""
        from sk8r.core.setup.models import PlannedAction
        from sk8r.trucks.shared.coverage import promise_lines

        if ctx.mode == "local":
            return []
        found = [(file, *read_installed(ctx.project_root, file.path)) for file in self.files]
        planned = [(file, snapshot, existing, file.wanted(existing)) for file, snapshot, existing in found]
        first = next((file for file, _, existing, wanted in planned if existing != wanted), None)
        return [
            PlannedAction(
                step_id=f"{self.name}.{Path(file.path).name}",
                owner=self.name,
                description=f"{file.description} for {self.title}",
                kind="write_file",
                relative_path=file.path,
                content=wanted,
                before_snapshot=snapshot,
                already_done=existing == wanted,
                changes=(
                    "Create file" if existing is None else file.update_note,
                    *(promise_lines(self) if file is first else ()),
                ),
            )
            for file, snapshot, existing, wanted in planned
        ]

    def check_setup(self, context: dict[str, Any]) -> dict[str, Any]:
        """Doctor's check: the files, the hook program and the agreement."""
        from sk8r.trucks.shared.coverage import missing_checks

        raw_root = context.get("project_root")
        if not isinstance(raw_root, (str, Path)):
            return self.broken("Doctor did not supply a project root.", self.files[0].path)
        root = Path(raw_root)
        is_installed = True
        try:
            states = {file: file.state_of(read_installed(root, file.path)[1]) for file in self.files}
            missing = [file.path for file in self.files if file.is_guard and states[file] == MISSING]
            is_installed = not missing
            result = self._missing_guard(missing) if missing else self._first_problem(root, states)
        except (Sk8rError, OSError, ValueError, RecursionError) as error:
            result = self.broken(
                f"Could not check the {self.title} setup: {error}",
                self.files[0].path,
                "Fix the file named in this message, then run Doctor again.",
            )
        notes = _legacy_template_notes(self)
        if is_installed:
            notes.extend(missing_checks(self))
            notes.extend(self.doctor_notes(root))
        return {**(result or {"status": "ok"}), **({"notes": notes} if notes else {})}

    def extension(self) -> Extension:
        """Everything sk8r needs to offer this truck as `--ext <name>`."""
        from sk8r.core.connection.models import (
            EXTENSION_API_VERSION,
            CheckSpec,
            CommandSpec,
            Extension,
            GuideTopic,
        )
        from sk8r.core.setup.models import SetupStep
        from sk8r.trucks.shared.coverage import promise_lines

        step = f"{self.name}.{self.setup_id}"
        paths = " and ".join(f"`{file.path}`" for file in self.files)
        how_to = (
            f"Preview with `sk8r --ext {self.name} setup plan --mode project`. Setup writes {paths}. "
            f"Check the result with `sk8r --ext {self.name} doctor`."
        )
        return Extension(
            name=self.name,
            version=self.version,
            api_version=EXTENSION_API_VERSION,
            commands=(
                CommandSpec(f"{self.name}-info", f"Show the {self.title} files and hook program", self._show_info),
            ),
            checks=(CheckSpec(step, f"{self.title} sk8r setup", self.check_setup),),
            setup_steps=(
                SetupStep(step, self.name, f"Install the sk8r files for {self.title}", self.plan_setup),
            ),
            guide_topic=GuideTopic(
                self.name,
                f"{self.title} truck",
                f"What sk8r checks in {self.title}, and how to set it up.",
                "\n\n".join((how_to, *promise_lines(self))),
            ),
        )

    def installed_hook_command(self, _root: Path) -> str:
        """The program that the installed files start. Override it when an older setup starts another name."""
        return self.hook_command

    def _own_files(self) -> tuple[str, ...]:
        return tuple(file.path for file in self.files)

    def _show_info(self, _args: tuple[str, ...]) -> dict[str, object]:
        files = [file.path for file in self.files]
        return {"truck": self.name, "files": files, "hook_command": self.hook_command, **self.info}

    def _finding(self, status: str, summary: str, path: str, fix_hint: str) -> dict[str, str]:
        hint = fix_hint or f"Review `sk8r --ext {self.name} setup plan --mode project`, then apply it."
        return {"status": status, "group": status, "summary": summary, "path": path, "fix_hint": hint}

    def _missing_guard(self, missing: list[str]) -> dict[str, str]:
        return self.tidy(
            f"The sk8r hooks for {self.title} are not installed (missing: {', '.join(missing)}).", missing[0]
        )

    def _first_problem(self, root: Path, states: dict[InstalledFile, str]) -> dict[str, str] | None:
        if problem := self.find_problem(root):
            return problem
        for file, state in states.items():
            if file.is_guard and state not in (READY, OUTDATED):
                return self.broken(f"The sk8r guard for {self.title} was changed or removed.", file.path)
        if problem := self._check_program(root) or self._check_agreement(root):
            return problem
        for file, state in states.items():
            if state == OUTDATED:
                if file.is_guard:
                    return self.tidy(f"The sk8r hooks for {self.title} are from an older version.", file.path)
                return self.tidy(f"The sk8r skill for {self.title} is from an older version.", file.path)
            if not file.is_guard and state in (MISSING, CHANGED):
                return self.tidy(f"The sk8r skill for {self.title} is missing or out of date.", file.path)
        return None

    def _check_program(self, root: Path) -> dict[str, str] | None:
        mod = sys.modules[__name__]
        subproc = mod.subprocess
        command, path = self.installed_hook_command(root), self.files[0].path
        hint = f"Install sk8r so `{command} --check` works in the shell that starts {self.title}."
        program = mod.find_program(command, project=root)
        if program is None:
            return self.broken(
                f"`{command}` is not on PATH outside this project, and {self.title} needs it.", path, hint
            )
        try:
            probe = subproc.run([program, "--check"], capture_output=True, timeout=5, check=False)
            failure = "" if probe.returncode == 0 else f"exit code {probe.returncode}"
        except (OSError, subproc.TimeoutExpired) as error:
            failure = str(error)
        return self.broken(f"`{command} --check` failed: {failure}", path, hint) if failure else None

    def _check_agreement(self, root: Path) -> dict[str, str] | None:
        from sk8r.trucks.shared.edit_guard import EditGuard

        policy = sys.modules[__name__].check_guard(root) if isinstance(self, EditGuard) else None
        if policy is None or policy.allowed:
            return None
        return self.broken(
            f"The write guard policy is not ready: {policy.reason}",
            policy.agreement_path or "sk8r.toml",
            policy.next_step or "Commit valid sk8r.toml and agreement files.",
        )


def __getattr__(name: str) -> Any:
    if name == "subprocess":
        import subprocess

        globals()[name] = subprocess
        return subprocess
    if name == "find_program":
        from sk8r.core.programs import find_program

        globals()[name] = find_program
        return find_program
    if name == "check_guard":
        from sk8r.guard import check_guard

        globals()[name] = check_guard
        return check_guard
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
