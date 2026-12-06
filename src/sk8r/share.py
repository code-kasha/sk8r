"""Prepare a local, scrubbed export of explicitly declared project files."""

from __future__ import annotations

import argparse
import codecs
import getpass
import json
import os
import re
import socket
import stat
import sys
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime
from fnmatch import fnmatchcase
from hashlib import sha256
from itertools import count
from pathlib import Path, PurePosixPath

from sk8r.checkpoint import resolve_folders
from sk8r.config import Config, ConfigError, load_config
from sk8r.defaults import DefaultsError, defaults_path
from sk8r.git import GitError, find_root

_README = PurePosixPath("README.md")
_SECRET_NAMES = (".env*", "*.pem", "*.key", "id_rsa*", "*credentials*.json", "*.p12", "*.pfx")
_SECRET_CONTENT = (
    ("private key block", re.compile(r"-----BEGIN (?:[A-Z0-9][A-Z0-9 -]* )?PRIVATE KEY-----")),
    ("cloud access key", re.compile(r"\b(?:(?:AKIA|ASIA)[A-Z0-9]{16}|AIza[A-Za-z0-9_-]{35})\b")),
    ("access token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
)
_ASSIGNMENT = re.compile(
    r"""(?<![\w.-])['"]?(?:[\w.-]*?)(?:password|secret|token)['"]?[ \t]*[:=][ \t]*"""
    r"""(?:"(?P<double>[^"\r\n]*)"|'(?P<single>[^'\r\n]*)'|(?P<bare>\$\{[A-Za-z_]\w*\}(?=[\s,;#}]|$)|[^\s,;#}'"]+))""",
    re.IGNORECASE,
)
_PLACEHOLDERS = {"", "none", "null", "true", "false"}
_JSON_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
_BAD_NAME = re.compile(r'[<>:"|?*/\\\x00-\x1f\x7f]')
_DEVICE = re.compile(r"^(?:CON|PRN|AUX|NUL|(?:COM|LPT)[1-9¹²³]) *(?:\.|$)", re.IGNORECASE)


class ShareError(ValueError):
    """A share plan could not be made or applied."""


@dataclass(frozen=True)
class SharedFile:
    """One approved output, with a fingerprint of its original bytes."""

    path: PurePosixPath
    digest: bytes
    content: bytes
    replacements: dict[str, int]


def _secret_reason(text: str) -> str | None:
    for reason, pattern in _SECRET_CONTENT:
        if pattern.search(text):
            return reason
    for match in _ASSIGNMENT.finditer(text):
        value = next(value for value in match.groups() if value is not None)
        if not value or (match["bare"] is not None and value.casefold() in _PLACEHOLDERS):
            continue
        if re.fullmatch(r"\$(?:\{[A-Za-z_]\w*\}|[A-Za-z_]\w*)|%[A-Za-z_]\w*%", value):
            continue
        if match["bare"] and value.startswith(("os.getenv(", "os.environ[", "process.env.")):
            continue
        return "literal password, secret or token assignment"
    return None


def _identifiers() -> re.Pattern[str]:
    home = Path.home()
    home_paths = {str(home), home.as_posix()}
    if os.name == "nt":
        home_paths |= {path.replace("\\", "\\\\") for path in home_paths}
    alternatives = {
        "home": home_paths,
        "user": {getpass.getuser(), home.name},
        "machine": {socket.gethostname()},
    }
    groups = []
    for kind, values in alternatives.items():
        values.discard("")
        if values:
            choices = "|".join(re.escape(value) for value in sorted(values, key=len, reverse=True))
            groups.append(rf"(?P<{kind}>(?<![^\W_])(?:{choices})(?![^\W_]))")
    return re.compile("|".join(groups), re.IGNORECASE)


def _scrub(text: str, identifiers: re.Pattern[str]) -> tuple[str, dict[str, int]]:
    # Match the original text once. A placeholder added for one identifier must not be scrubbed again.
    counts: dict[str, int] = {}

    def replace(match: re.Match[str]) -> str:
        kind = match.lastgroup
        assert kind is not None
        counts[kind] = counts.get(kind, 0) + 1
        return f"<{kind}>"

    return identifiers.sub(replace, text), counts


def _scrub_json(text: str, identifiers: re.Pattern[str]) -> tuple[str, dict[str, int]]:
    def check_keys(pairs: list[tuple[str, object]]) -> None:
        originals: dict[str, str] = {}
        for name, _ in pairs:
            scrubbed, _ = _scrub(name, identifiers)
            if originals.setdefault(scrubbed, name) != name:
                raise ShareError("redaction would give distinct JSON keys the same name")

    def reject_constant(_token: str) -> None:
        raise ShareError("must be valid JSON; NaN and Infinity are not JSON numbers")

    try:
        json.loads(text, object_pairs_hook=check_keys, parse_int=str, parse_float=str, parse_constant=reject_constant)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ShareError("must be valid JSON so escaped strings can be checked") from exc

    # Keep the original spacing and numeric literals by replacing only strings that changed.
    normalized: list[str] = []
    output: list[str] = []
    counts: dict[str, int] = {}
    end = 0
    for match in _JSON_STRING.finditer(text):
        token = match[0]
        value: str = json.loads(token)
        if reason := _secret_reason(value):
            raise ShareError(reason)
        scrubbed, replacements = _scrub(value, identifiers)
        for kind, number in replacements.items():
            counts[kind] = counts.get(kind, 0) + number
        before = text[end : match.start()]
        normalized.extend((before, json.dumps(value, ensure_ascii=False)))
        output.extend((before, json.dumps(scrubbed) if replacements else token))
        end = match.end()
    # Check the decoded keys and values together for literal assignments.
    tail = text[end:]
    if reason := _secret_reason("".join(normalized) + tail):
        raise ShareError(reason)
    return "".join(output) + tail, counts


def _local_stat(path: Path) -> os.stat_result:
    info = path.lstat()
    reparse = getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    if stat.S_ISLNK(info.st_mode) or reparse:
        raise ShareError("symbolic links and junctions are refused")
    return info


def _source_stat(root: Path, relative: PurePosixPath) -> os.stat_result:
    path = root
    for part in relative.parts[:-1]:
        path /= part
        if not stat.S_ISDIR(_local_stat(path).st_mode):
            raise ShareError("a parent is not a directory")
    info = _local_stat(path / relative.name)
    if not stat.S_ISREG(info.st_mode):
        raise ShareError("must name a regular file")
    return info


def _read_source(root: Path, relative: PurePosixPath) -> bytes:
    before = _source_stat(root, relative)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(root / relative, flags), "rb") as handle:
        opened = os.fstat(handle.fileno())
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(before, opened):
            raise ShareError("file changed while it was opened")
        data = handle.read()
        after = _source_stat(root, relative)
        if not os.path.samestat(opened, after) or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
            len(data),
            after.st_mtime_ns,
            after.st_ctime_ns,
        ):
            raise ShareError("file changed while it was read")
    return data


def _portable(part: str) -> bool:
    return bool(part) and not (_BAD_NAME.search(part) or part.endswith((" ", ".")) or _DEVICE.match(part))


def _path_key(path: PurePosixPath) -> str:
    return unicodedata.normalize("NFC", path.as_posix()).casefold()


def _prepare_file(
    root: Path, relative: PurePosixPath, private: tuple[Path, ...], identifiers: re.Pattern[str]
) -> SharedFile:
    if not relative.parts or not all(map(_portable, relative.parts)):
        raise ShareError("must use a portable file path")
    names = [part.casefold() for part in relative.parts]
    if ".git" in names or any(fnmatchcase(name, pattern) for name in names for pattern in _SECRET_NAMES):
        raise ShareError("Git metadata or a secret-looking file name")
    if _scrub(relative.as_posix(), identifiers)[1]:
        raise ShareError("the file path contains a local identifier; rename it before sharing")
    if any((root / relative).is_relative_to(folder) for folder in private):
        raise ShareError("file is inside a private folder")
    raw = _read_source(root, relative)
    encoding = "utf-8-sig" if raw.startswith(codecs.BOM_UTF8) else "utf-8"
    try:
        text = raw.decode(encoding)
    except UnicodeDecodeError as exc:
        raise ShareError("must be UTF-8 text so its contents can be checked") from exc
    if "\0" in text:
        raise ShareError("must be text so its contents can be checked")
    if relative.suffix.casefold() == ".json":
        scrubbed, replacements = _scrub_json(text, identifiers)
    else:
        if reason := _secret_reason(text):
            raise ShareError(reason)
        scrubbed, replacements = _scrub(text, identifiers)
    return SharedFile(relative, sha256(raw).digest(), scrubbed.encode(encoding), replacements)


def _plan(root: Path, config: Config) -> list[SharedFile]:
    if not config.share_include:
        raise ShareError("declare the files in [share] include in sk8r.toml")
    identifiers = _identifiers()
    private = tuple(
        folder.path.resolve()
        for folder in resolve_folders(root, config)
        if folder.spec.private and folder.path is not None
    )
    files = []
    problems = []
    # Reject collisions before writing, including distinct names that alias on Windows or macOS.
    names: dict[str, PurePosixPath] = {}
    leaves: set[str] = set()
    for relative in config.share_include:
        name, _ = _scrub(relative.as_posix(), identifiers)
        try:
            for path in reversed(relative.parents):
                key = _path_key(path)
                if names.get(key, path) != path or key in leaves:
                    raise ShareError("path conflicts with another export file")
                names[key] = path
            key = _path_key(relative)
            if key in names:
                raise ShareError("path conflicts with another export entry")
            names[key] = relative
            leaves.add(key)
            files.append(_prepare_file(root, relative, private, identifiers))
        except (ShareError, OSError) as exc:
            problems.append(f"{name!r}: {str(exc) if isinstance(exc, ShareError) else exc.strerror}")
    if problems:
        raise ShareError("share refused:\n  " + "\n  ".join(problems))
    return files


def _destination(root: Path, requested: Path) -> Path:
    if requested.exists() or requested.is_symlink():
        raise ShareError(f"destination already exists: {requested}")
    target = requested.resolve()
    if target.is_relative_to(root) or root.is_relative_to(target):
        raise ShareError("destination must be a new directory outside the project")
    if target.exists():
        raise ShareError(f"destination already exists: {target}")
    return target


def _change_summary(item: SharedFile) -> str:
    return ", ".join(f"{count} <{kind}>" for kind, count in sorted(item.replacements.items())) or "no replacements"


def _readme_path(files: list[SharedFile]) -> PurePosixPath:
    used = {item.path.parts[0].casefold() for item in files}
    if _README.name.casefold() not in used:
        return _README
    for number in count(1):
        name = f"README.share-{number}.md"
        if name.casefold() not in used:
            return PurePosixPath(name)
    raise AssertionError("unreachable: a finite file list cannot exhaust README names")


def _write(target: Path, files: list[SharedFile], readme: PurePosixPath) -> None:
    for parent in reversed(target.parents):
        _ensure_directory(parent)
    target.mkdir()
    try:
        for item in files:
            path = target / item.path
            _require_directory(target)
            directory = target
            for part in item.path.parts[:-1]:
                directory /= part
                _ensure_directory(directory)
            with path.open("xb") as handle:
                handle.write(item.content)
        lines = ["# Shareable project files", "", "Replacements by file", ""]
        lines.extend(f"    {item.path.as_posix()}  ({_change_summary(item)})" for item in files)
        lines.extend(("", "Review the files before sharing. These checks cannot identify every secret.", ""))
        _require_directory(target)
        with (target / readme).open("xb") as handle:
            handle.write("\n".join(lines).encode("utf-8"))
    except (OSError, ShareError) as exc:
        raise ShareError(f"export incomplete at {target}; use a new destination to retry: {exc}") from exc


def _ensure_directory(path: Path) -> None:
    path.mkdir(exist_ok=True)
    _require_directory(path)


def _require_directory(path: Path) -> None:
    if not stat.S_ISDIR(_local_stat(path).st_mode):
        raise ShareError("an export parent is not a directory")


def _approve(args: argparse.Namespace) -> bool:
    try:
        return args.yes or (
            not args.json and sys.stdin.isatty() and input("Create this export? [y/N] ").strip().lower() in ("y", "yes")
        )
    except EOFError:
        return False


def _default_destination(config: Config) -> Path:
    name = config.project.name
    if not _portable(name):
        raise ShareError("project.name is not a portable directory name; specify a destination with --to")
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    return defaults_path().parent / "share" / name / timestamp


def command(args: argparse.Namespace) -> int:
    """Plan or create a shareable folder, asking once before any write."""
    result: dict[str, object] = {"share_version": 1, "done": False, "dry_run": args.dry_run}
    try:
        root = find_root(args.project or Path.cwd())
        config = load_config(root)
        requested = (args.to or _default_destination(config)).expanduser().absolute()
        target = _destination(root, requested)
        files = _plan(root, config)
        readme = _readme_path(files)
        result.update(
            path=str(target),
            files=[{"path": str(item.path), "replacements": item.replacements} for item in files],
            readme=str(readme),
        )
        if not args.json:
            print(f"Share export to {target}")
            for item in files:
                print(f"  {item.path}: {_change_summary(item)}")
        if not args.dry_run:
            if not _approve(args):
                raise ShareError("confirmation required; review the plan and use --yes")
            if _destination(root, requested) != target or _plan(root, load_config(root)) != files:
                raise ShareError("the share plan changed during approval; review it again")
            _write(target, files, readme)
            result["done"] = True
            if not args.json:
                print(f"Created {target}")
    except (ShareError, ConfigError, DefaultsError, GitError, OSError, RuntimeError) as exc:
        message = exc.describe() if isinstance(exc, ConfigError) else str(exc)
        if args.json:
            result["error"] = message
            print(json.dumps(result))
        else:
            print(f"sk8r: {message}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result))
    return 0
