"""
Written by: GPT-6.2 Sol, Claude Opus 5.6, DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon, GPT-6.3 Astra
Reviewed by: Gemini Helium (High), Gemini 4 Neon (High), GPT-6.3 Astra, Gemini Carbon (High), Claude Opus 5.6
Date: 2026-12-30
Docs: src/sk8r/docs/code/trucks/shared.md
"""

from __future__ import annotations

from sk8r.trucks.shared.events import _PathDiagnostic

_BEGIN = "*** Begin Patch"
_END = "*** End Patch"
_MOVE = "*** Move to: "
_OPERATIONS = {"*** Add File: ": "add", "*** Delete File: ": "delete", "*** Update File: ": "update"}


def _checked_path(raw: str) -> str:
    if not raw or raw != raw.strip() or raw.strip("\ufeff") != raw or any(ord(char) < 32 for char in raw):
        raise _PathDiagnostic("Ambiguous whitespace or control characters in a patch path.", message_id="guard.unsafe_target", details={"recovery": "patch"})
    return raw


def extract_patch_paths(patch_text: str) -> tuple[str, ...]:
    lines = patch_text.strip(" \t\r\n").replace("\r\n", "\n").split("\n")
    if len(lines) < 3 or lines[0] != _BEGIN or lines[-1] != _END:
        raise _PathDiagnostic("Expected a plain patch with begin and end markers.", message_id="guard.unsafe_target", details={"recovery": "patch"})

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
                    raise _PathDiagnostic("Unrecognized or ambiguous patch directive.", message_id="guard.unsafe_target", details={"recovery": "patch"})
            elif operation == "add" and line.startswith("+"):
                pass
            elif operation != "update" or not (not line or line.startswith(("+", "-", "@@"))):
                raise _PathDiagnostic("Unrecognized patch hunk.", message_id="guard.unsafe_target", details={"recovery": "patch"})
            can_move = False

    if not paths:
        raise _PathDiagnostic("No file targets in patch input.", message_id="guard.unsafe_target", details={"recovery": "patch"})
    return tuple(dict.fromkeys(paths))
