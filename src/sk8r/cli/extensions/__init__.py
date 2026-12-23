"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Carbon (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

from sk8r.cli.extensions.commands import cmd_ext_list, cmd_ext_run, ext_list_to_dict
from sk8r.cli.extensions.guard import (
    run_contained,
    safe_text,
    scoped_trusted_sys_path,
    trusted_search_paths,
)
from sk8r.cli.extensions.loader import (
    EXTENSION_ENTRY_POINT_GROUP,
    discover_extension_entry_points,
    dispatch_after_action,
    enforce_before_action,
    load_requested_extensions,
)
from sk8r.cli.extensions.sanitize import wrap_extension

__all__ = [
    "EXTENSION_ENTRY_POINT_GROUP",
    "cmd_ext_list",
    "cmd_ext_run",
    "discover_extension_entry_points",
    "dispatch_after_action",
    "enforce_before_action",
    "ext_list_to_dict",
    "load_requested_extensions",
    "run_contained",
    "safe_text",
    "scoped_trusted_sys_path",
    "trusted_search_paths",
    "wrap_extension",
]
