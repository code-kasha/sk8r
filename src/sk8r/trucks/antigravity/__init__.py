"""
Written by: Gemini 4 Neon, Claude Opus 5.6
Reviewed by: pending
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/antigravity.md
"""

from sk8r.trucks.antigravity.truck import AntigravityTruck

build_antigravity_extension = AntigravityTruck().extension

__all__ = ["AntigravityTruck", "build_antigravity_extension"]
