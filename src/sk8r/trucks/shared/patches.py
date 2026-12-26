"""
Written by: GPT-6.2 Sol, Claude Opus 5.6, DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon
Reviewed by: Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

from sk8r.core.errors import UnsafePathError

_BEGIN = "*** Begin Patch"
_END = "*** End Patch"
_MOVE = "*** Move to: "
_OPERATIONS = {"*** Add File: ": "add", "*** Delete File: ": "delete", "*** Update File: ": "update"}


def _checked_path(raw: str) -> str:
    if not raw or raw != raw.strip() or raw.strip("\ufeff") != raw or any(ord(char) < 32 for char in raw):
        raise UnsafePathError("Ambiguous whitespace or control characters in a patch path.")
    return raw


def extract_patch_paths(patch_text: str) -> tuple[str, ...]:
    lines = patch_text.strip(" \t\r\n").replace("\r\n", "\n").split("\n")
    if len(lines) < 3 or lines[0] != _BEGIN or lines[-1] != _END:
        raise UnsafePathError("Expected a plain patch with begin and end markers.")

    paths: list[str] = []
    operation = ""
    can_move = False
    for line in lines[1:-1]:
        if operation == "update" and line.startswith(" "):
            can_move = False
            continue
        header = line.lstrip()
        for prefix, next_operation in _OPERATIONS.items():
            if header.startswith(prefix):
                paths.append(_checked_path(header[len(prefix) :]))
                operation = next_operation
                can_move = operation == "update"
                break
        else:
            if can_move and line.startswith(_MOVE):
                paths.append(_checked_path(line[len(_MOVE) :]))
            elif header.startswith("***"):
                if operation != "update" or line.rstrip() != "*** End of File":
                    raise UnsafePathError("Unrecognized or ambiguous patch directive.")
            elif operation == "add" and line.startswith("+"):
                pass
            elif operation != "update" or not (not line or line.startswith(("+", "-", "@@"))):
                raise UnsafePathError("Unrecognized patch hunk.")
            can_move = False

    if not paths:
        raise UnsafePathError("No file targets in patch input.")
    return tuple(dict.fromkeys(paths))
