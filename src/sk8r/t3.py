"""Pure T3 script assembly and safe repository-file merging."""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from sk8r.config import Config, is_loopback_url
from sk8r.safewrite import read_regular


class T3FileError(ValueError):
    """The shared script file is malformed."""


def build_scripts(config: Config, *, trusted: bool = False) -> list[dict[str, Any]]:
    """Build deterministic scripts without accessing files or running commands."""
    result: list[dict[str, Any]] = []
    used: set[str] = set()
    bases: list[str] = []
    for name, profile in config.run.items():
        for variant in (None, *profile.variants):
            prefix = name + (f"-{variant}" if variant else "")
            for tab in profile.tabs:
                slug = re.sub(r"[^a-z0-9._-]+", "-", tab.title.lower()).strip("-") or "tab"
                bases.append(f"sk8r-{prefix}-{slug}")
                if is_loopback_url(tab.check_url or tab.preview_url):
                    bases.append(f"sk8r-{prefix}-{slug}-check")
        if profile.setup or profile.env is not None:
            bases.append(f"sk8r-{name}-setup")
    counts = Counter(bases)

    def unique(base: str, identity: str) -> str:
        candidate = base
        if counts[base] > 1 or candidate in used:
            candidate += "-" + hashlib.sha256(identity.encode()).hexdigest()[:12]
        while candidate in used:
            candidate += "-x"
        used.add(candidate)
        return candidate

    # Reserve setup ids first so a tab named setup cannot take them.
    for name, profile in config.run.items():
        if profile.setup or profile.env is not None:
            used.add(f"sk8r-{name}-setup")
    for name, profile in config.run.items():
        for variant in (None, *profile.variants):
            prefix = name + (f"-{variant}" if variant else "")
            for index, tab in enumerate(profile.tabs, 1):
                slug = re.sub(r"[^a-z0-9._-]+", "-", tab.title.lower()).strip("-") or "tab"
                ref = tab.title if re.fullmatch(r"[A-Za-z0-9._-]+", tab.title) else str(index)
                if (ref.isascii() and ref.isdigit()) or ref.startswith("-"):
                    ref = str(index)
                script: dict[str, Any] = {
                    "id": unique(f"sk8r-{prefix}-{slug}", f"{name}/{variant}/{tab.title}"),
                    "name": tab.title + (f" ({variant})" if variant else ""),
                    "command": f"sk8r start {prefix if variant is None else name + ' ' + variant} --tab {ref} --here",
                    "icon": "play",
                    "runOnWorktreeCreate": False,
                }
                if tab.preview_url:
                    script["previewUrl"] = tab.preview_url
                result.append(script)
                if is_loopback_url(tab.check_url or tab.preview_url):
                    result.append(
                        {
                            "id": unique(f"sk8r-{prefix}-{slug}-check", f"{name}/{variant}/{tab.title}/check"),
                            "name": tab.title + " check" + (f" ({variant})" if variant else ""),
                            "command": f"sk8r verify {name}" + (f" {variant}" if variant else "") + f" --tab {ref}",
                            "icon": "test",
                            "runOnWorktreeCreate": False,
                        }
                    )
        if profile.setup or profile.env is not None:
            result.append(
                {
                    "id": f"sk8r-{name}-setup",
                    "name": f"{name} setup",
                    "command": f"sk8r setup {name} --yes",
                    "icon": "configure",
                    "runOnWorktreeCreate": profile.setup_on_worktree and trusted,
                }
            )
    return result


def read_t3(path: Path) -> tuple[bytes | None, dict[str, Any]]:
    """Read a regular JSON object with a scripts array; reject unsafe inputs."""
    old = read_regular(path)
    data = json.loads(old.decode("utf-8")) if old is not None else {}
    if not isinstance(data, dict) or not isinstance(data.get("scripts", []), list):
        raise T3FileError("invalid t3.json: expected an object with a scripts array")
    if any(
        not isinstance(script, dict) or not isinstance(script.get("id", ""), str) for script in data.get("scripts", [])
    ):
        raise T3FileError("t3.json scripts must be objects with string ids when present")
    return old, data


def owned_scripts(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract sk8r scripts in file order."""
    return [script for script in data.get("scripts", []) if script.get("id", "").startswith("sk8r-")]


def merge_scripts(data: dict[str, Any], scripts: list[dict[str, Any]]) -> dict[str, Any]:
    """Replace owned scripts at their first position, preserving other script order and keys."""
    merged = []
    inserted = False
    for script in data.get("scripts", []):
        if script.get("id", "").startswith("sk8r-"):
            if not inserted:
                merged.extend(scripts)
                inserted = True
        else:
            merged.append(script)
    if not inserted:
        merged.extend(scripts)
    return {**data, "scripts": merged}
