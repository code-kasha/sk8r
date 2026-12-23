"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/settings.md
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sk8r.core.errors import SetupError
from sk8r.core.settings.toml.scan import (
    TomlAssignment,
    find_key_eq,
    line_eol_split,
    parse_table_header,
    scan_toml_segment,
)


@dataclass(frozen=True)
class TomlLayout:
    first_table_line: int | None
    section_headers: dict[tuple[str, ...], int]
    section_last_line: dict[tuple[str, ...], int]
    assignments: dict[tuple[str, ...], TomlAssignment]


def scan_toml_layout(lines: list[str], config_path: Path) -> TomlLayout:
    current_section: tuple[str, ...] | None = ()
    ml_quote: str | None = None
    bracket_depth = 0
    first_table_line: int | None = None
    section_headers: dict[tuple[str, ...], int] = {}
    section_last_line: dict[tuple[str, ...], int] = {}
    assignments: dict[tuple[str, ...], TomlAssignment] = {}
    active_multiline_path: tuple[str, ...] | None = None

    for idx, line in enumerate(lines):
        body, _ = line_eol_split(line)
        if ml_quote is not None or bracket_depth > 0:
            ml_quote, bracket_depth, _ = scan_toml_segment(body, 0, ml_quote, bracket_depth)
            if current_section is not None:
                section_last_line[current_section] = idx
            if ml_quote is None and bracket_depth == 0:
                active_multiline_path = None
            continue

        stripped = body.lstrip(" \t")
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("["):
            parsed_header = parse_table_header(body)
            if parsed_header is None:
                raise SetupError(
                    f"sk8r: can't safely update `{config_path}` around `{stripped}`; edit it by hand."
                )
            is_array, sec_path = parsed_header
            if first_table_line is None:
                first_table_line = idx
            if is_array or sec_path is None:
                current_section = None
            else:
                current_section = sec_path
                section_headers[sec_path] = idx
                section_last_line[sec_path] = idx
            continue

        found_eq = find_key_eq(body)
        if found_eq is None:
            raise SetupError(
                f"sk8r: can't safely parse `{config_path}` line {idx + 1} without losing formatting; edit it by hand."
            )
        key_parts, eq_idx = found_eq
        rhs_start = eq_idx + 1
        val_start = rhs_start
        while val_start < len(body) and body[val_start] in (" ", "\t"):
            val_start += 1
        is_inline_table = val_start < len(body) and body[val_start] == "{"

        ml_quote, bracket_depth, comment_idx = scan_toml_segment(body, rhs_start, None, 0)
        is_multiline = ml_quote is not None or bracket_depth > 0
        val_end = comment_idx if comment_idx is not None else len(body)
        while val_end > val_start and body[val_end - 1] in (" ", "\t"):
            val_end -= 1

        if current_section is not None:
            full_path = current_section + key_parts
            assignments[full_path] = TomlAssignment(
                line_idx=idx,
                val_start=val_start,
                val_end=val_end,
                is_multiline=is_multiline,
                is_inline_table=is_inline_table,
                ambiguous=(full_path in assignments),
            )
            section_last_line[current_section] = idx
            if is_multiline:
                active_multiline_path = full_path

    if active_multiline_path is not None:
        raise SetupError(
            f"sk8r: can't safely update `{config_path}` because `{'.'.join(active_multiline_path)}` is unterminated."
        )
    return TomlLayout(first_table_line, section_headers, section_last_line, assignments)
