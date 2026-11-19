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


# T3 accepts script ids of 1 to 24 lowercase letters, digits or hyphens.
T3_ID_LIMIT = 24
T3_ID = re.compile(rf"[a-z0-9-]{{1,{T3_ID_LIMIT}}}")
_TAIL = 6


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "tab"


def _base(profile: str, variant: str | None, title: str) -> str:
    return "-".join(("sk8r", _slug(profile), *((_slug(variant),) if variant else ()), _slug(title)))


def _hashed(base: str, identity: str) -> str:
    """``base`` cut to fit T3's limit, ending in a short hash of what the button is."""
    tail = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:_TAIL]
    head = base[: T3_ID_LIMIT - _TAIL - 1].rstrip("-")
    return f"{head}-{tail}"


def build_scripts(config: Config, *, trusted: bool = False) -> list[dict[str, Any]]:
    """Build deterministic scripts without accessing files or running commands.

    Every id fits T3's rule (``T3_ID``). An id that is too long, or that two buttons would share,
    keeps its start and ends in a hash of the button's identity, so it stays stable when tabs move.
    """
    result: list[dict[str, Any]] = []
    used: set[str] = set()
    bases: list[str] = []
    for name, profile in config.run.items():
        for variant in (None, *profile.variants):
            for tab in profile.tabs:
                base = _base(name, variant, tab.title)
                bases.append(base)
                if is_loopback_url(tab.check_url or tab.preview_url):
                    bases.append(base + "-check")
    counts = Counter(bases)

    def unique(base: str, identity: str, *, shared: bool = False) -> str:
        candidate = base
        if shared or len(base) > T3_ID_LIMIT or candidate in used:
            candidate = _hashed(base, identity)
        salt = 0
        while candidate in used:
            salt += 1
            candidate = _hashed(base, f"{identity}#{salt}")
        used.add(candidate)
        return candidate

    # Reserve setup ids first so a tab named setup cannot take them.
    setup_ids = {
        name: unique(f"sk8r-{_slug(name)}-setup", f"{name}/setup")
        for name, profile in config.run.items()
        if profile.setup or profile.env is not None
    }
    for name, profile in config.run.items():
        for variant in (None, *profile.variants):
            prefix = name + (f"-{variant}" if variant else "")
            for index, tab in enumerate(profile.tabs, 1):
                ref = tab.title if re.fullmatch(r"[A-Za-z0-9._-]+", tab.title) else str(index)
                if (ref.isascii() and ref.isdigit()) or ref.startswith("-"):
                    ref = str(index)
                base = _base(name, variant, tab.title)
                script: dict[str, Any] = {
                    "id": unique(base, f"{name}/{variant}/{tab.title}", shared=counts[base] > 1),
                    "name": tab.title + (f" ({variant})" if variant else ""),
                    "command": f"sk8r start {prefix if variant is None else name + ' ' + variant} --tab {ref} --here",
                    "icon": "play",
                    "runOnWorktreeCreate": False,
                }
                if tab.preview_url:
                    script["previewUrl"] = tab.preview_url
                result.append(script)
                if is_loopback_url(tab.check_url or tab.preview_url):
                    check = base + "-check"
                    result.append(
                        {
                            "id": unique(check, f"{name}/{variant}/{tab.title}/check", shared=counts[check] > 1),
                            "name": tab.title + " check" + (f" ({variant})" if variant else ""),
                            "command": f"sk8r verify {name}" + (f" {variant}" if variant else "") + f" --tab {ref}",
                            "icon": "test",
                            "runOnWorktreeCreate": False,
                        }
                    )
        if name in setup_ids:
            result.append(
                {
                    "id": setup_ids[name],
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
