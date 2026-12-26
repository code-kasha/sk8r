"""
Written by: DeepSeek V4.1 Flash (via OpenCode), Gemini 4 Neon, Claude Opus 5.6
Reviewed by: Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/opencode.md
"""

from __future__ import annotations

from sk8r.trucks.opencode.truck import OpenCodeTruck

build_opencode_extension = OpenCodeTruck().extension

__all__ = ["OpenCodeTruck", "build_opencode_extension"]
