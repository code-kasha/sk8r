"""Load the packaged agent guide; Markdown is the single source of instructions."""

import re
from importlib import resources
from typing import TypedDict

from sk8r import __version__


class Guide(TypedDict):
    """Versioned guide wire representation."""

    guide_version: int
    sk8r_version: str
    steps: list[str]
    rules: list[str]
    text: str


def load_guide() -> Guide:
    """Read the UTF-8 package resource and derive its version, steps and rules."""
    text = resources.files("sk8r").joinpath("guide.md").read_text(encoding="utf-8")
    heading, steps = text.split("## Steps\n", 1)
    steps, rules = steps.split("## Rules\n", 1)
    version = re.search(r"\(version (\d{1,9})\)", heading)
    if version is None:
        raise ValueError("guide template needs a version of at most nine digits")
    return {
        "guide_version": int(version[1]),
        "sk8r_version": __version__,
        "steps": [step.rstrip() for step in re.split(r"^\d+\. ", steps, flags=re.MULTILINE)[1:]],
        "rules": re.findall(r"^- (.+)$", rules, re.MULTILINE),
        "text": text,
    }
