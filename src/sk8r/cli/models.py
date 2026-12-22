"""
Written by: Gemini 4 Neon
Reviewed by: GPT-6.3 Astra, Gemini 4 Helium, Claude Opus 5.5
Date: 2026-12-23
Docs: src/sk8r/docs/code/cli.md
"""

from __future__ import annotations

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2


class CliUsageError(Exception):
    pass
