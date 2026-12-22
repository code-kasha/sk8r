"""
Written by: Gemini 4 Neon
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5
Date: 2026-12-22
Docs: src/sk8r/docs/code/core/settings.md
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from sk8r.core.errors import SetupError
from sk8r.core.settings.toml_layout import scan_toml_layout
from sk8r.core.settings.toml_render import toml_key, toml_value


def _flatten_updates(
    existing: dict[str, Any],
    desired: dict[str, Any],
    prefix: tuple[str, ...] = (),
) -> list[tuple[tuple[str, ...], Any]]:
    updates: list[tuple[tuple[str, ...], Any]] = []
    for key, new_val in desired.items():
        path = prefix + (key,)
        if key not in existing:
            if isinstance(new_val, dict):
                updates.extend(_flatten_updates({}, new_val, path))
            else:
                updates.append((path, new_val))
        else:
            old_val = existing[key]
            if isinstance(old_val, dict) and isinstance(new_val, dict):
                updates.extend(_flatten_updates(old_val, new_val, path))
            elif old_val != new_val:
                if isinstance(new_val, dict):
                    updates.extend(_flatten_updates({}, new_val, path))
                else:
                    updates.append((path, new_val))
    return updates


def _assemble_patched_lines(
    modified_lines: list[str],
    *,
    first_table_line: int | None,
    root_insertions: list[str],
    insertions_after: dict[int, list[str]],
    new_sections: dict[tuple[str, ...], list[tuple[str, Any]]],
    newline: str,
) -> str:
    out_lines: list[str] = []
    root_insert_at: int | None = None
    if root_insertions:
        if first_table_line is not None:
            pos = first_table_line
            while pos > 0 and not modified_lines[pos - 1].strip():
                pos -= 1
            root_insert_at = pos
        else:
            root_insert_at = len(modified_lines)

    for idx, line in enumerate(modified_lines):
        if root_insert_at is not None and idx == root_insert_at:
            if out_lines and not out_lines[-1].endswith(("\n", "\r")):
                out_lines[-1] += newline
            out_lines.extend(root_insertions)
            root_insert_at = None
        out_lines.append(line)
        if idx in insertions_after:
            if not out_lines[-1].endswith(("\n", "\r")):
                out_lines[-1] += newline
            out_lines.extend(insertions_after[idx])

    if root_insert_at is not None:
        if out_lines and not out_lines[-1].endswith(("\n", "\r")):
            out_lines[-1] += newline
        out_lines.extend(root_insertions)

    for section, pairs in new_sections.items():
        if out_lines and not out_lines[-1].endswith(("\n", "\r")):
            out_lines[-1] += newline
        if out_lines and out_lines[-1].strip():
            out_lines.append(newline)
        out_lines.append(f"[{'.'.join(toml_key(p) for p in section)}]{newline}")
        for key, val in pairs:
            out_lines.append(f"{toml_key(key)} = {toml_value(val)}{newline}")

    return "".join(out_lines)


def patch_toml_preserving_comments(
    raw_text: str,
    existing_data: dict[str, Any],
    desired_data: dict[str, Any],
    config_path: Path,
) -> str:
    updates = _flatten_updates(existing_data, desired_data)
    if not updates:
        return raw_text

    newline = "\r\n" if "\r\n" in raw_text else "\n"
    lines = raw_text.splitlines(keepends=True)
    layout = scan_toml_layout(lines, config_path)

    modified_lines = list(lines)
    insertions_after: dict[int, list[str]] = {}
    root_insertions: list[str] = []
    new_sections: dict[tuple[str, ...], list[tuple[str, Any]]] = {}

    for full_path, new_val in updates:
        if full_path in layout.assignments:
            entry = layout.assignments[full_path]
            if entry.is_multiline or entry.is_inline_table or entry.ambiguous:
                raise SetupError(
                    f"sk8r: can't safely update `{'.'.join(full_path)}` in `{config_path}` without discarding its formatting; edit `{config_path}` by hand."
                )
            old_line = modified_lines[entry.line_idx]
            modified_lines[entry.line_idx] = (
                old_line[: entry.val_start] + toml_value(new_val) + old_line[entry.val_end :]
            )
            continue

        for depth in range(1, len(full_path)):
            ancestor = full_path[:depth]
            if ancestor in layout.assignments:
                raise SetupError(
                    f"sk8r: can't safely add `{'.'.join(full_path)}` to inline table `{'.'.join(ancestor)}` in `{config_path}` without discarding its formatting; edit `{config_path}` by hand."
                )

        section, key = full_path[:-1], full_path[-1]
        rendered_line = f"{toml_key(key)} = {toml_value(new_val)}{newline}"
        if section == ():
            root_insertions.append(rendered_line)
        elif section in layout.section_headers:
            insertions_after.setdefault(layout.section_last_line[section], []).append(rendered_line)
        else:
            new_sections.setdefault(section, []).append((key, new_val))

    patched_text = _assemble_patched_lines(
        modified_lines,
        first_table_line=layout.first_table_line,
        root_insertions=root_insertions,
        insertions_after=insertions_after,
        new_sections=new_sections,
        newline=newline,
    )
    try:
        verified = tomllib.loads(patched_text)
    except tomllib.TOMLDecodeError as exc:
        raise SetupError(
            f"sk8r: couldn't safely update `{config_path}` without corrupting TOML ({exc}); edit `{config_path}` by hand."
        ) from exc
    if verified != desired_data:
        raise SetupError(
            f"sk8r: couldn't safely update `{config_path}` while preserving its layout; edit `{config_path}` by hand."
        )
    return patched_text
