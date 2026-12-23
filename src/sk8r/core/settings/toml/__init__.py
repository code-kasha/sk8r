"""
Written by: Gemini 4 Neon
Reviewed by: Gemini Carbon (High)
Date: 2026-12-23
Docs: src/sk8r/docs/code/core/settings.md
"""

from __future__ import annotations

from sk8r.core.settings.toml.layout import TomlLayout, scan_toml_layout
from sk8r.core.settings.toml.patch import patch_toml_preserving_comments
from sk8r.core.settings.toml.render import diff_config_dicts, dump_toml, toml_key, toml_value
from sk8r.core.settings.toml.scan import (
    TomlAssignment,
    find_key_eq,
    line_eol_split,
    parse_table_header,
    parse_toml_key_path,
    scan_toml_segment,
)

__all__ = [
    "TomlAssignment",
    "TomlLayout",
    "diff_config_dicts",
    "dump_toml",
    "find_key_eq",
    "line_eol_split",
    "parse_table_header",
    "parse_toml_key_path",
    "patch_toml_preserving_comments",
    "scan_toml_layout",
    "scan_toml_segment",
    "toml_key",
    "toml_value",
]
