"""
Written by: Claude Opus 5.6
Reviewed by: pending
Date: 2026-12-24
Docs: src/sk8r/docs/code/guard.md
"""

from __future__ import annotations

import os
from pathlib import Path


def is_same_file(path: Path, root: Path, relative_path: str) -> bool:
    try:
        return os.path.samefile(path, root.joinpath(*relative_path.split("/")))
    except (FileNotFoundError, NotADirectoryError):
        return False
