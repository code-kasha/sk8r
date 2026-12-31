"""
Written by: Gemini 4 Neon, Claude Opus 5.6, GPT-6.3 Astra
Reviewed by: Gemini 4 Helium, GPT-6.3 Astra, Claude Opus 5.5, GPT-6.2 Sol, Gemini Helium (Medium)
Date: 2026-12-30
Docs: src/sk8r/docs/INDEX.md
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sk8r import docs

__version__ = "0.8.0rc2"
__all__ = ["__version__", "docs"]


def __getattr__(name: str) -> object:
    if name == "docs":
        module = import_module("sk8r.docs")
        globals()["docs"] = module
        return module
    raise AttributeError(f"module 'sk8r' has no attribute {name!r}")
