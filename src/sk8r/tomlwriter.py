r"""A small canonical TOML writer for ``[run]`` profiles.

It writes exactly the shapes the ``sk8r.toml`` schema allows under ``[run]``:
strings, arrays of strings and arrays of commands, in a fixed key order. The
caller validates the data first; anything else is a programming error and
raises ``TypeError``. Reading the output back with ``tomllib`` gives the same
data that was written. Text uses ``\n``; the caller converts newline style.
"""

from __future__ import annotations

import re
from typing import Any

_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")
_SHORT_ESCAPES = {
    "\\": "\\\\",
    '"': '\\"',
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
}
# Line and paragraph separators are legal inside TOML strings, but escaping them
# keeps every value on one physical line in any editor.
_ESCAPED_SEPARATORS = (0x2028, 0x2029)


def toml_string(value: str) -> str:
    """Return ``value`` as a TOML basic string; non-ASCII text stays readable."""
    if not isinstance(value, str):
        raise TypeError(f"expected a string, not {type(value).__name__}")
    parts = ['"']
    for char in value:
        code = ord(char)
        if char in _SHORT_ESCAPES:
            parts.append(_SHORT_ESCAPES[char])
        elif code < 0x20 or 0x7F <= code <= 0x9F or code in _ESCAPED_SEPARATORS:
            parts.append(f"\\u{code:04X}")
        else:
            parts.append(char)
    parts.append('"')
    return "".join(parts)


def toml_key(key: str) -> str:
    """Return ``key`` bare when TOML allows it, otherwise as a quoted string."""
    return key if _BARE_KEY.match(key) else toml_string(key)


def _strings(value: Any) -> str:
    if not isinstance(value, list):
        raise TypeError(f"expected an array, not {type(value).__name__}")
    return "[" + ", ".join(toml_string(item) for item in value) + "]"


def _commands(value: Any) -> str:
    """One command stays on one line; several get a line each."""
    if not isinstance(value, list):
        raise TypeError(f"expected an array of commands, not {type(value).__name__}")
    if len(value) <= 1:
        return "[" + ", ".join(_strings(command) for command in value) + "]"
    return "[\n" + "".join(f"  {_strings(command)},\n" for command in value) + "]"


def _table(value: Any, allowed: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise TypeError(f"expected a table, not {type(value).__name__}")
    unexpected = [key for key in value if key not in allowed]
    if unexpected:
        raise TypeError(f"unexpected keys: {', '.join(unexpected)}")
    return value


def dump_profiles(run: dict[str, Any]) -> str:
    """Write validated ``[run]`` profiles as TOML text ending in one newline."""
    blocks: list[list[str]] = []
    for name, raw_profile in run.items():
        profile = _table(raw_profile, ("description", "requires", "hint", "tabs", "variants", "setup", "env"))
        head = f"run.{toml_key(name)}"
        lines = [f"[{head}]"]
        if "description" in profile:
            lines.append(f"description = {toml_string(profile['description'])}")
        if "requires" in profile:
            lines.append(f"requires = {_strings(profile['requires'])}")
        if "hint" in profile:
            lines.append(f"hint = {toml_string(profile['hint'])}")
        profile_block = len(blocks)
        blocks.append(lines)

        for raw_tab in profile.get("tabs", []):
            tab = _table(raw_tab, ("title", "dir", "commands", "preview_url", "check_url", "check_timeout"))
            lines = [f"[[{head}.tabs]]"]
            if "title" in tab:
                lines.append(f"title = {toml_string(tab['title'])}")
            if "dir" in tab:
                lines.append(f"dir = {toml_string(tab['dir'])}")
            if "commands" in tab:
                lines.append(f"commands = {_commands(tab['commands'])}")
            for key in ("preview_url", "check_url", "check_timeout"):
                if key in tab:
                    rendered = str(tab[key]) if key == "check_timeout" else toml_string(tab[key])
                    lines.append(f"{key} = {rendered}")
            blocks.append(lines)

        if "setup" in profile and not profile["setup"]:
            # Preserve an explicit empty list in round trips.
            blocks[profile_block].append("setup = []")
        for raw_setup in profile.get("setup", []):
            setup = _table(raw_setup, ("description", "dir", "commands", "ready", "inputs", "sqlite_database"))
            lines = [f"[[{head}.setup]]"]
            for key in ("description", "dir", "commands", "ready", "inputs", "sqlite_database"):
                if key in setup:
                    value = setup[key]
                    rendered = (
                        _commands(value)
                        if key == "commands"
                        else _strings(value)
                        if key in ("ready", "inputs")
                        else toml_string(value)
                    )
                    lines.append(f"{key} = {rendered}")
            blocks.append(lines)

        if "env" in profile:
            env = profile["env"]
            lines = [f"[{head}.env]"]
            for key in ("file", "example", "required"):
                if key in env:
                    value = _strings(env[key]) if key == "required" else toml_string(env[key])
                    lines.append(f"{key} = {value}")
            blocks.append(lines)
            if "defaults" in env:
                blocks.append(
                    [
                        f"[{head}.env.defaults]",
                        *[f"{toml_key(key)} = {toml_string(value)}" for key, value in env["defaults"].items()],
                    ]
                )

        if "variants" in profile:
            variants = _table(profile["variants"], tuple(profile["variants"]))
            if not variants:
                blocks.append([f"[{head}.variants]"])
            for variant_name, raw_variant in variants.items():
                variant = _table(raw_variant, ("description", "replace"))
                variant_head = f"{head}.variants.{toml_key(variant_name)}"
                if "description" in variant or "replace" not in variant:
                    lines = [f"[{variant_head}]"]
                    if "description" in variant:
                        lines.append(f"description = {toml_string(variant['description'])}")
                    blocks.append(lines)
                if "replace" in variant:
                    replace = _table(variant["replace"], tuple(variant["replace"]))
                    lines = [f"[{variant_head}.replace]"]
                    lines += [f"{toml_key(title)} = {_commands(commands)}" for title, commands in replace.items()]
                    blocks.append(lines)
    return "\n\n".join("\n".join(lines) for lines in blocks) + "\n"
