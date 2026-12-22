"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/settings.md
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sk8r.core.errors import SafetyLooseningError, SettingsError
from sk8r.core.messages import MessageCatalogue
from sk8r.core.settings.defaults import default_core_specs
from sk8r.core.settings.models import LoadedSettings, ResolvedSetting, SettingSpec
from sk8r.core.settings.validate import read_toml_file, validate_document


class SettingsStore:
    def __init__(self, *, catalogue: MessageCatalogue | None = None) -> None:
        self._specs: dict[str, dict[str, SettingSpec]] = {}
        self.catalogue = catalogue or MessageCatalogue()
        for spec in default_core_specs():
            self.register(spec)

    def register(self, spec: SettingSpec) -> None:
        if not spec.section or not spec.key:
            raise SettingsError("Setting section and key can't be empty.")
        if spec.section == "messages":
            raise SettingsError("Section `messages` is reserved for message wording overrides.")
        section_map = self._specs.setdefault(spec.section, {})
        existing = section_map.get(spec.key)
        if existing is not None and existing.owner != spec.owner:
            raise SettingsError(
                f"Setting `{spec.full_key}` is already registered by `{existing.owner}`; "
                f"`{spec.owner}` can't replace it."
            )
        section_map[spec.key] = spec

    def register_many(self, specs: list[SettingSpec] | tuple[SettingSpec, ...]) -> None:
        for spec in specs:
            self.register(spec)

    def specs(self) -> tuple[SettingSpec, ...]:
        return tuple(
            self._specs[section][key]
            for section in sorted(self._specs)
            for key in sorted(self._specs[section])
        )

    def _raise_for_problems(
        self,
        file_label: str,
        problems: list[str],
        *,
        safety_error: bool = False,
    ) -> None:
        if len(problems) == 1:
            msg, msg_id = f"sk8r: `{file_label}`: {problems[0]}.", "core.05a"
        else:
            header = self.catalogue.render("core.05b", file=file_label, count=len(problems))
            msg = f"{header}\n" + "\n".join(f"  - {item}" for item in problems)
            msg_id = "core.05b"
        if safety_error:
            raise SafetyLooseningError(msg, problems=problems, message_id="core.06s")
        raise SettingsError(msg, problems=problems, message_id=msg_id)

    def load(
        self,
        *,
        user_defaults_path: Path | None = None,
        project_config_path: Path | None = None,
        user_data: dict[str, Any] | None = None,
        project_data: dict[str, Any] | None = None,
    ) -> LoadedSettings:
        values: dict[str, dict[str, Any]] = {}
        sources: dict[str, dict[str, str]] = {}
        for section, sec_specs in self._specs.items():
            values[section] = {
                key: list(spec.default) if isinstance(spec.default, list) else spec.default
                for key, spec in sec_specs.items()
            }
            sources[section] = {key: "default" for key in sec_specs}

        raw_user: dict[str, Any] = {}
        user_label = "user defaults"
        if user_data is not None:
            raw_user = user_data
        elif user_defaults_path is not None and Path(user_defaults_path).exists():
            user_label = str(user_defaults_path)
            raw_user = read_toml_file(Path(user_defaults_path), self.catalogue)

        user_sections, message_overrides, user_problems = validate_document(
            self._specs, self.catalogue, raw_user, allow_messages=True
        )
        if user_problems:
            self._raise_for_problems(user_label, user_problems)

        for section, items in user_sections.items():
            for key, val in items.items():
                values[section][key] = val
                sources[section][key] = "user"

        raw_project: dict[str, Any] = {}
        project_label = "sk8r.toml"
        if project_data is not None:
            raw_project = project_data
        elif project_config_path is not None and Path(project_config_path).exists():
            project_label = str(project_config_path)
            raw_project = read_toml_file(Path(project_config_path), self.catalogue)

        project_sections, _, project_problems = validate_document(
            self._specs, self.catalogue, raw_project, allow_messages=False
        )
        safety_problems: list[str] = []
        for section, items in project_sections.items():
            for key, val in items.items():
                spec = self._specs[section][key]
                if spec.safety_rank is not None:
                    baseline_val = values[section][key]
                    if spec.safety_rank(val) < spec.safety_rank(baseline_val):
                        safety_problems.append(
                            self.catalogue.render(
                                "core.06s",
                                where=spec.full_key,
                                user_value=baseline_val,
                                project_value=val,
                            )
                        )
                        continue
                values[section][key] = val
                sources[section][key] = "project"

        all_project_problems = project_problems + safety_problems
        if all_project_problems:
            self._raise_for_problems(
                project_label,
                all_project_problems,
                safety_error=bool(safety_problems) and not project_problems,
            )

        self.catalogue.apply_user_overrides(message_overrides)

        resolved = tuple(
            ResolvedSetting(
                section=section,
                key=key,
                value=values[section][key],
                source=sources[section][key],
                owner=self._specs[section][key].owner,
                description=self._specs[section][key].description,
                is_safety=self._specs[section][key].safety_rank is not None,
            )
            for section in sorted(self._specs)
            for key in sorted(self._specs[section])
        )
        return LoadedSettings(
            values=values,
            sources=sources,
            message_overrides=message_overrides,
            resolved=resolved,
        )
