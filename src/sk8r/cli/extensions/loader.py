"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

import importlib.metadata
import unicodedata
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

from sk8r.cli.extensions.guard import run_contained, trusted_search_paths
from sk8r.cli.extensions.sanitize import wrap_extension
from sk8r.cli.models import CliUsageError
from sk8r.core.connection.models import Extension, ExtensionFailure
from sk8r.core.errors import ExtensionError
from sk8r.core.project import Project

EXTENSION_ENTRY_POINT_GROUP = "sk8r.extensions"


def _has_control_chars(value: str) -> bool:
    return any(unicodedata.category(ch) in ("Cc", "Zl", "Zp") for ch in value)


def discover_extension_entry_points(
    *, project_root: Path | None = None
) -> tuple[importlib.metadata.EntryPoint, ...]:
    trusted_paths = trusted_search_paths(project_root)
    found = [
        ep
        for dist in importlib.metadata.distributions(path=trusted_paths)
        for ep in dist.entry_points
        if ep.group == EXTENSION_ENTRY_POINT_GROUP
    ]
    return tuple(sorted(found, key=lambda ep: (ep.name, ep.value)))


def _make_entry_point_factory(
    name: str,
    entry_point: importlib.metadata.EntryPoint,
    trusted_paths: list[str],
    *,
    json_mode: bool = False,
) -> Any:
    def _resolve() -> Extension:
        def _load() -> Extension:
            loaded: Any = entry_point.load()
            if issubclass(type(loaded), Extension):
                resolved = cast(Extension, loaded)
            elif callable(loaded):
                built = loaded()
                if not issubclass(type(built), Extension):
                    raise ExtensionError(f"Entry point `{name}` factory must return an Extension.")
                resolved = cast(Extension, built)
            else:
                raise ExtensionError(
                    f"Entry point `{name}` must resolve to an Extension or zero-arg factory."
                )
            wrapped = wrap_extension(resolved, trusted_paths, json_mode=json_mode)
            if wrapped.name != name:
                raise ExtensionError(
                    f"Entry point `{name}` returned Extension named `{wrapped.name}`; names must match."
                )
            return wrapped

        return run_contained(
            _load,
            trusted_paths,
            f"entry point `{name}`",
            json_mode=json_mode,
            preserve_usage=False,
            prefix_detail=False,
        )

    return _resolve


def load_requested_extensions(
    project: Project,
    names: Sequence[str],
    *,
    strict: bool = True,
    json_mode: bool = False,
) -> None:
    if not names:
        return
    for raw in names:
        if not raw or not raw.strip() or _has_control_chars(raw):
            raise CliUsageError(
                "Extension name must be a non-empty single line without control characters."
            )
    requested = tuple(dict.fromkeys(names))
    trusted_paths = trusted_search_paths(project.project_root)

    by_name: dict[str, list[importlib.metadata.EntryPoint]] = {}
    for ep in discover_extension_entry_points(project_root=project.project_root):
        by_name.setdefault(ep.name, []).append(ep)

    for name in requested:
        matches = by_name.get(name, [])
        if not matches:
            raise ExtensionError(
                f"sk8r: extension `{name}` is not installed in entry-point group `{EXTENSION_ENTRY_POINT_GROUP}`."
            )
        if len(matches) > 1:
            raise ExtensionError(
                f"sk8r: extension `{name}` is ambiguous ({len(matches)} entry points installed)."
            )

    for name in requested:
        before_failures = len(project.connection.failures())
        factory = _make_entry_point_factory(name, by_name[name][0], trusted_paths, json_mode=json_mode)

        def _register_one(ext_name: str = name, ext_factory: Any = factory) -> bool:
            return project.connection.load_factory(ext_name, ext_factory)

        ok = run_contained(
            _register_one,
            trusted_paths,
            f"extension `{name}`",
            json_mode=json_mode,
            preserve_usage=False,
        )
        if strict and not ok:
            new_failures = project.connection.failures()[before_failures:]
            if new_failures:
                latest = new_failures[-1]
                raise ExtensionError(
                    f"sk8r: extension `{latest.name}` failed during {latest.stage}: {latest.reason}"
                )
            raise ExtensionError(f"sk8r: failed to load extension `{name}`.")


def enforce_before_action(project: Project, action_label: str, payload: dict[str, Any]) -> None:
    try:
        decision = project.connection.dispatch_before_action(payload)
    except SystemExit as exc:
        raise ExtensionError(
            f"sk8r: {action_label} blocked by extension calling sys.exit({exc.code})."
        ) from None
    if not decision.allowed:
        raise ExtensionError(
            f"sk8r: {action_label} blocked by extension `{decision.owner}`: {decision.reason}"
        )


def dispatch_after_action(project: Project, payload: dict[str, Any]) -> tuple[ExtensionFailure, ...]:
    before = len(project.connection.failures())
    try:
        project.connection.dispatch_moment("after_action", payload)
    except SystemExit as exc:
        return (
            *project.connection.failures()[before:],
            ExtensionFailure(name="extension", stage="moment:after_action", reason=f"called sys.exit({exc.code})"),
        )
    return project.connection.failures()[before:]
