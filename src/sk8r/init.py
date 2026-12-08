"""``sk8r init --preset``: add a preset's profiles to a repository's ``sk8r.toml``.

Planning and writing are separate. :func:`plan_init` reads, renders and validates
the whole resulting file in memory and changes nothing; :func:`write_plan`
replaces the file atomically. Existing text is never rewritten: the new profiles
are appended to the bytes already there, in the file's own newline style.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sk8r.config import CONFIG_FILE, ConfigError, parse_config
from sk8r.presets import Preset
from sk8r.safewrite import SafeWriteError, read_regular
from sk8r.tomlwriter import dump_profiles, toml_string

_GENERATED_BODY = re.compile(r"# sk8r generated body ([0-9]{1,9}) ([a-f0-9]{64})")


class InitError(Exception):
    """``sk8r.toml`` cannot be created or extended; nothing was written."""


@dataclass(frozen=True)
class InitPlan:
    """What ``init`` would write: the target, the text to add and the file's bytes before and after."""

    target: Path
    creating: bool
    profiles: tuple[str, ...]
    addition: str  # the exact text to add, with "\n" line endings
    old_bytes: bytes | None
    new_bytes: bytes


def _existing(target: Path) -> bytes | None:
    """Return the current file's bytes, or ``None`` when there is no file; links are refused."""
    try:
        return read_regular(target)
    except SafeWriteError as exc:
        raise InitError(str(exc)) from exc


def _command_line(preset: Preset, overrides: dict[str, str], renames: dict[str, str]) -> str:
    def quoted(value: str) -> str:
        return f'"{value}"' if not value or any(char.isspace() for char in value) else value

    words = ["sk8r", "init", "--preset", preset.name]
    words += [f"--set {name}={quoted(value)}" for name, value in overrides.items()]
    words += [f"--rename {old}={new}" for old, new in renames.items()]
    return " ".join(words)


def _generated_body(run: dict[str, Any]) -> str:
    """Preserve proof of the original block when rendering depended on local settings."""
    body = dump_profiles(run)
    if any(entry.get("sqlite_database") for profile in run.values() for entry in profile.get("setup", [])):
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        return f"# sk8r generated body {len(body)} {digest}\n{body}"
    return body


def plan_init(
    root: Path,
    preset: Preset,
    overrides: dict[str, str] | None = None,
    renames: dict[str, str] | None = None,
) -> InitPlan:
    """Work out exactly what ``init`` would write, validating everything first.

    Raises :class:`sk8r.presets.PresetError` for bad values or renames and
    :class:`InitError` for anything wrong with the target file or the result.
    """
    overrides = dict(overrides or {})
    renames = dict(renames or {})
    target = root / CONFIG_FILE
    old = _existing(target)
    choices = preset.identify(root, overrides)
    resolved = {k: str(v["value"]) for k, v in choices.items()}
    run = preset.render(resolved, renames, root=root)
    block = f"# Added by {_command_line(preset, overrides | {k: v for k, v in resolved.items() if v != preset.params[k].default}, renames)}\n{_generated_body(run)}"

    if old is None:
        newline = "\n"
        addition = f"schema_version = 1\n\n[project]\nname = {toml_string(root.name)}\n\n{block}"
        new = addition.encode("utf-8")
    else:
        fix = f"Fix {CONFIG_FILE} first; `sk8r config check` shows the problems. Nothing written."
        try:
            old_text = old.decode("utf-8")
            current = parse_config(tomllib.loads(old_text), source=target, root=root)
        except UnicodeDecodeError as exc:
            raise InitError(f"{target} is not valid UTF-8: {exc}\n{fix}") from exc
        except tomllib.TOMLDecodeError as exc:
            raise InitError(f"{target} is not valid TOML: {exc}\n{fix}") from exc
        except ConfigError as exc:
            raise InitError(f"{exc.describe()}\n{fix}") from exc

        conflicts = [name for name in run if name in current.run]
        if conflicts:
            lines = [
                f"{target} already has {'a profile' if len(conflicts) == 1 else 'profiles'} named: {', '.join(conflicts)}"
            ]
            lines.append(
                "Add the preset under another name: " + " ".join(f"--rename {name}=<new-name>" for name in conflicts)
            )
            lines.append("Nothing written.")
            raise InitError("\n".join(lines))

        newline = "\r\n" if old.count(b"\r\n") * 2 > old.count(b"\n") else "\n"
        separator = ""
        if not old.endswith(b"\n"):
            separator = "\n\n"
        elif not old.endswith((b"\n\n", b"\n\r\n")):
            separator = "\n"
        addition = separator + block
        new = old + addition.replace("\n", newline).encode("utf-8")

    try:
        result = parse_config(tomllib.loads(new.decode("utf-8")), source=target, root=root)
    except tomllib.TOMLDecodeError as exc:
        raise InitError(
            f"adding these profiles would make {target} invalid TOML: {exc}\n"
            "For example, `run = { ... }` written as an inline table cannot be extended. Nothing written."
        ) from exc
    except ConfigError as exc:
        raise InitError(f"the result would not be valid; nothing written.\n{exc.describe()}") from exc
    if any(name not in result.run for name in run):
        raise InitError(f"the new profiles would not be read back from {target}; nothing written.")
    return InitPlan(
        target=target,
        creating=old is None,
        profiles=tuple(run),
        addition=addition,
        old_bytes=old,
        new_bytes=new,
    )


def write_plan(plan: InitPlan, *, command: str = "sk8r init") -> None:
    """Replace the target atomically: a temporary file beside it, then ``os.replace``."""
    try:
        from sk8r.journal import write_file

        write_file(plan.target.parent, plan.target, plan.old_bytes, plan.new_bytes, command=command)
    except SafeWriteError as exc:
        raise InitError(str(exc)) from exc


def plan_replace(
    root: Path, preset: Preset, overrides: dict[str, str], renames: dict[str, str], profile: str
) -> InitPlan:
    """Replace only an unchanged generated block; preserve all surrounding bytes."""
    import difflib

    from sk8r.presets import MARKER, load_preset, parse_marker

    target = root / CONFIG_FILE
    old = _existing(target)
    if old is None:
        raise InitError("No configuration to replace.")
    text = old.decode("utf-8")
    newline = "\r\n" if b"\r\n" in old else "\n"
    matches = list(MARKER.finditer(text))
    resolved = {k: v["value"] for k, v in preset.identify(root, overrides).items()}
    run = preset.render(resolved, renames, root=root)
    if profile not in run:
        raise InitError("Replacement preset does not provide that profile.")
    for match in matches:
        name, recorded, renamed = parse_marker(match[1])
        if name != preset.name:
            continue
        # A project preset is the repository's own source of truth: replacing its profile after the
        # preset changed is the point (G1), so a block that differs is shown, not refused.
        own = preset.origin == "project"
        try:
            original = load_preset(name, root).render(recorded, renamed)
        except Exception:
            if not own:
                raise
            original = run
        if profile not in original:
            continue
        if len(original) != 1 or len(run) != 1:
            raise InitError("Replacement requires a single-profile generated block.")
        start = match.start()
        body = match.end() + (1 if text[match.end() :].startswith("\n") else 0)
        expected = dump_profiles(original).replace("\n", newline)
        if "inputs = " not in text[body:]:
            for item in original.values():
                for entry in item.get("setup", []):
                    entry.pop("inputs", None)
            expected = dump_profiles(original).replace("\n", newline)
        fingerprint, separator, remaining = text[body:].partition(newline)
        if separator and (seal := _GENERATED_BODY.fullmatch(fingerprint)):
            recorded_body = remaining.replace("\r\n", "\n")[: int(seal[1])]
            if hashlib.sha256(recorded_body.encode("utf-8")).hexdigest() == seal[2]:
                expected = fingerprint + newline + recorded_body.replace("\n", newline)
        # Stop at the next unrelated table or generated-block marker.
        end = len(text)
        for boundary in re.finditer(r"^(?:# Added by |\[)", text[body:], re.MULTILINE):
            line = text[body + boundary.start() :].splitlines()[0]
            if line.startswith("# Added by ") or not re.match(r"\[\[?run\." + re.escape(profile) + r"(?:\]|\.)", line):
                end = body + boundary.start()
                break
        if text[body:].startswith(expected):
            end = body + len(expected)
        actual = text[body:end]
        replacement = f"# Added by {_command_line(preset, resolved, renames)}\n{_generated_body(run)}".replace(
            "\n", newline
        )
        new = (text[:start] + replacement + text[end:]).encode("utf-8")
        diff = "".join(
            difflib.unified_diff(
                text.splitlines(keepends=True),
                new.decode().splitlines(keepends=True),
                fromfile="sk8r.toml",
                tofile="sk8r.toml (proposed)",
            )
        )
        if actual != expected and not own:
            raise InitError(
                "Generated block was modified. Ask your AI to propose a repair from the diff for your review. "
                "Nothing written.\n" + diff
            )
        parse_config(tomllib.loads(new.decode()), source=target, root=root)
        return InitPlan(target, False, (profile,), diff, old, new)
    raise InitError("No generated block for that profile; nothing written.")
