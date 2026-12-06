"""Local application settings: byte-preserving edits and name-only diagnostics."""

import base64
import hashlib
import re
import secrets
from datetime import date
from pathlib import Path
from typing import Any

from sk8r.paths import resolve_inside, validate_relative
from sk8r.safewrite import read_regular, replace_file

KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
LINE = re.compile(r"^(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)[ \t]*=[ \t]*")


def validate(env: Any) -> list[str]:
    """Validate settings without including configured values in errors."""
    errors = []
    if not isinstance(env, dict):
        return ["must be a table"]
    if set(env) - {"file", "example", "required", "defaults"}:
        errors.append("unknown env setting")
    for field in ("file", "example"):
        if field not in env:
            continue
        try:
            value = env[field]
            if not isinstance(value, str):
                raise TypeError
            path = validate_relative(value)
            if not path.parts or ".git" in path.parts or any(c in value for c in "\r\n"):
                raise ValueError
        except (TypeError, ValueError):
            errors.append(field + " must be a repository-relative file path")
    required = env.get("required", [])
    if not isinstance(required, list) or any(not isinstance(k, str) or not KEY.fullmatch(k) for k in required):
        errors.append("required must contain valid key names")
    defaults = env.get("defaults", {})
    if not isinstance(defaults, dict):
        errors.append("defaults must be a table")
    else:
        for key, value in defaults.items():
            if not KEY.fullmatch(key):
                errors.append("defaults contains an invalid key name")
            elif not isinstance(value, str) or any(c in value for c in "\r\n\0"):
                errors.append(key + " must have a single-line string default")
            elif re.search(r"[{}]", value.replace("{generate:secret}", "")):
                errors.append(key + " contains an unsupported token")
    return errors


def parse(raw: bytes) -> dict[str, tuple[int, bool, int, int]]:
    """Return last occurrence line, emptiness and value span for each dotenv key."""
    result = {}
    for index, line in enumerate(raw.decode("utf-8-sig").splitlines(keepends=True)):
        match = LINE.match(line.lstrip(" \t"))
        if match is None:
            continue
        start = len(line) - len(line.lstrip(" \t")) + match.end()
        tail = line[start:].rstrip("\r\n")
        if tail.startswith(("'", '"')):
            quote = tail[0]
            end = 1
            while end < len(tail):
                if tail[end] == quote and (end == 0 or tail[end - 1] != "\\"):
                    break
                end += 1
            value = tail[1:end]
            stop = start + min(end + 1, len(tail))
        else:
            value = re.split(r"(?:^|\s)#", tail, maxsplit=1)[0].rstrip()
            stop = start + len(value)
        result[match[1]] = (index, not value, start, stop)
    return result


def inspect(root: Path, env: dict[str, Any]) -> tuple[Path, bytes | None, list[str], list[str]]:
    """Return required absent and empty key names, and the subset covered by defaults.

    The project decides which keys matter (G5): the example file's keys and the explicitly
    ``required`` ones. A default fills only such a key; without an example file and with nothing
    required, nothing is written, because sk8r cannot know what the app reads.
    """
    path = resolve_inside(root, validate_relative(env.get("file", ".env")))
    raw = read_regular(path)
    example = resolve_inside(root, validate_relative(env.get("example", ".env.example")))
    sample = read_regular(example)
    required = dict.fromkeys([*parse(sample or b""), *env.get("required", [])])
    existing = parse(raw or b"")
    missing = [key for key in required if key not in existing or existing[key][1]]
    return path, raw, missing, [key for key in missing if key in env.get("defaults", {})]


def apply(root: Path, env: dict[str, Any]) -> None:
    """Fill empty last occurrences and append absent defaults after explicit approval."""
    path, old, missing, keys = inspect(root, env)
    if keys:
        original = old or b""
        bom = original.startswith(b"\xef\xbb\xbf")
        text = original.decode("utf-8-sig")
        lines = text.splitlines(keepends=True)
        newline = "\r\n" if "\r\n" in text else "\n"
        occurrences = parse(original)
        additions = []
        edits = {}
        for key in keys:
            value = env["defaults"][key].replace("{generate:secret}", secrets.token_urlsafe(50))
            # Quoting keeps comments and whitespace inside literal defaults.
            rendered = '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
            if key in occurrences:
                index, _, start, stop = occurrences[key]
                edits[index] = (
                    start,
                    len(rendered.encode("utf-8")),
                    base64.b64encode(lines[index][start:stop].encode("utf-8")).decode(),
                )
                lines[index] = lines[index][:start] + rendered + lines[index][stop:]
            else:
                additions.append(key + "=" + rendered + newline)
        changes = []
        offset = 3 if bom else 0
        for index, line in enumerate(lines):
            if index in edits:
                start, length, prior = edits[index]
                changes.append([offset + len(line[:start].encode("utf-8")), length, prior])
            offset += len(line.encode("utf-8"))
        text = "".join(lines)
        unappended = len(text.encode("utf-8"))
        if additions:
            if text and not text.endswith(("\n", "\r")):
                text += newline
            text += f"# Added by sk8r setup (local development), {date.today().isoformat()}" + newline
            text += "".join(additions)
        new = (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")
        from sk8r.journal import check_writable, record

        check_writable(root)
        replace_file(path, old, new)
        record(
            root,
            path,
            "env-created" if old is None else "env-modified",
            command="sk8r setup",
            sha256=hashlib.sha256(new).hexdigest(),
            keys=keys,
            edits=changes,
            appended_bytes=len(text.encode("utf-8")) - unappended,
        )
        print(f"added {summarize_keys(keys)} to {env.get('file', '.env')}")
    outstanding = [key for key in missing if key not in keys]
    if outstanding:
        describe_missing(outstanding, env)


def summarize_keys(keys: list[str]) -> str:
    """Bound name-only diagnostics for large example files."""
    return ", ".join(keys[:8]) + (f" and {len(keys) - 8} more (see .env.example)" if len(keys) > 8 else "")


def describe_missing(missing: list[str], env: dict[str, Any]) -> None:
    """Separate explicitly required keys from optional example settings."""
    required = [key for key in missing if key in env.get("required", [])]
    optional = [key for key in missing if key not in env.get("required", [])]
    if required:
        print("Required app settings not set: " + summarize_keys(required))
    if optional:
        print("Optional app settings, not set: " + summarize_keys(optional))
