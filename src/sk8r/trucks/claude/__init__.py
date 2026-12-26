"""
Written by: Claude Opus 5.6
Reviewed by: Gemini Helium (High)
Date: 2026-12-25
Docs: src/sk8r/docs/code/trucks/claude.md
"""

from sk8r.trucks.claude.truck import ClaudeTruck

build_claude_extension = ClaudeTruck().extension

__all__ = ["ClaudeTruck", "build_claude_extension"]
